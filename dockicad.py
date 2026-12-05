"""KiCad netlist import: components and nets -> SysKeel parts, ports and wires.

Reads a KiCad netlist (.net, "KiCad" format; KiCad 5 to 9). A .kicad_sch is exported to a netlist
first with kicad-cli when that is installed. Python standard library only.
"""
import os
import re
import shutil
import subprocess
import tempfile

PASSIVE = re.compile(r"^(R|C|L|FB|TP|H|MH|NT|JP|RN|CN|F)\d", re.I)  # resistors, capacitors, test points, holes…
POWER = re.compile(r"^(GND\w*|AGND|DGND|PGND|VSS\w*|VCC\w*|VDD\w*|VBAT\w*|VBUS\w*|VIN\w*|VSYS|VMOT\w*|VM|VSERVO\w*|VLOGIC\w*|PWR\w*|"
                   r"V[A-Z][A-Z0-9_]*|"  # VBUCK, VOUT_5: rails named V-something, written in capitals
                   r"\+?\d+V\d*|\+?\d+V|\+?\d+\.\d+V|\w+_\+?\d+V\d*|\+?\d+V\d*_\w+)$")  # …and 5V_RPI, MCU_3V3
SUPPLY_IN = re.compile(r"BAT|VIN|VBUS|VSYS|SUPPLY|^PWR", re.I)  # a rail that feeds a converter rather than comes out of one
KICAD_CLI = ["kicad-cli", "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
             r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe", r"C:\Program Files\KiCad\8.0\bin\kicad-cli.exe"]


class KicadError(Exception):
    pass


def _sexp(text):
    """Tiny S-expression reader: lists of strings."""
    tok = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text)
    stack, cur = [], []
    for t in tok:
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t.startswith('"') else t)
    return cur


def _get(node, key):
    return next((x for x in node if isinstance(x, list) and x and x[0] == key), None)


def _val(node, key, default=""):
    n = _get(node, key)
    return n[1] if n and len(n) > 1 and isinstance(n[1], str) else default


def find_files(root):
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "build", "__pycache__")]
        for f in files:
            if f.endswith((".net", ".kicad_sch")) and "-backups" not in base:
                out.append(os.path.relpath(os.path.join(base, f), root))
    # a .net first, and top-level schematics before sheets (shorter paths first)
    return sorted(out, key=lambda p: (not p.endswith(".net"), p.count(os.sep), p))


def _cli():
    for c in KICAD_CLI:
        if shutil.which(c) or os.path.isfile(c):
            return shutil.which(c) or c
    return None


def _fn(fn, pin):
    """The pin's name. KiCad 10 writes it with the pin number on the end ("PA1_27" for pin 27 named PA1)."""
    return fn[: -len(pin) - 1] if pin and fn.endswith("_" + pin) and len(fn) > len(pin) + 1 else fn


def read(root, rel):
    path = os.path.normpath(os.path.join(root, rel))
    if not path.startswith(os.path.realpath(root)) and not os.path.exists(path):
        raise KicadError("no such file")
    if not os.path.isfile(path):
        raise KicadError(f"{rel} not found")
    if path.endswith(".kicad_sch"):
        cli = _cli()
        if not cli:
            raise KicadError("Reading a .kicad_sch needs kicad-cli (comes with KiCad 7+). "
                             "Or export one in KiCad: Schematic Editor › File › Export › Netlist… (KiCad format) and pick the .net")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "x.net")
            r = subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", out, path], capture_output=True, text=True, timeout=120)
            if r.returncode or not os.path.exists(out):
                raise KicadError("kicad-cli failed: " + (r.stderr or r.stdout).strip()[-300:])
            text = open(out, encoding="utf-8").read()
    else:
        text = open(path, encoding="utf-8", errors="replace").read()
    tree = _sexp(text)
    exp = next((x for x in tree if isinstance(x, list) and x and x[0] == "export"), None)
    if not exp:
        raise KicadError(f"{rel} is not a KiCad netlist (KiCad format, S-expressions)")
    comps = []
    for c in (_get(exp, "components") or [])[1:]:
        if not (isinstance(c, list) and c and c[0] == "comp"):
            continue
        lib = _get(c, "libsource") or []
        sheet = _get(c, "sheetpath") or []
        comps.append({"ref": _val(c, "ref"), "value": _val(c, "value"), "footprint": _val(c, "footprint"),
                      "part": _val(lib, "part"), "lib": _val(lib, "lib"), "sheet": _val(sheet, "names").strip("/")})
    nets = []
    for n in (_get(exp, "nets") or [])[1:]:
        if not (isinstance(n, list) and n and n[0] == "net"):
            continue
        nodes = [{"ref": _val(x, "ref"), "pin": _val(x, "pin"), "fn": _fn(_val(x, "pinfunction"), _val(x, "pin")), "type": _val(x, "pintype")}
                 for x in n if isinstance(x, list) and x and x[0] == "node"]
        nets.append({"name": _val(n, "name"), "nodes": nodes})
    return comps, nets


def short_net(name):
    return name.rsplit("/", 1)[-1] or name


def ident(s, fallback="pin"):
    t = re.sub(r"\W+", "_", s.replace("+", "")).strip("_")
    if not t:
        return fallback
    return ("v" + t) if t[0].isdigit() else t


def voltage(name):
    n = re.sub(r"^\w+_(?=\+?\d+V)", "", short_net(name).upper()).lstrip("+")
    n = re.sub(r"^(\d+V\d*)_\w+$", r"\1", n)  # 5V_RPI -> 5V
    if n.startswith(("GND", "VSS")) or n in ("AGND", "DGND", "PGND"):
        return "0 V"
    m = re.match(r"^(\d+)V(\d+)$", n) or re.match(r"^(\d+(?:\.\d+)?)V$", n)
    if m:
        return f"{m.group(1)}.{m.group(2)} V" if m.lastindex == 2 else f"{m.group(1)} V"
    return ""


def power_port(name):
    n = short_net(name).lstrip("+")
    return n if re.match(r"^[A-Za-z_]", n) else "pwr_" + re.sub(r"\W+", "_", n)


def motor_nets(nets, kinds, boards=()):
    """Nets that carry motor current though their names say nothing (M1A, M1A_S): a net that reaches an actuator,
    or one between a driver and parts that are on such nets (the shunt of a current sensor in the motor line)."""
    act = set()
    for n in nets:
        refs = {x["ref"] for x in n["nodes"] if x["ref"] in kinds}
        if not is_power(n["name"]) and not refs & set(boards) and any(kinds.get(r) == "actuator" for r in refs):
            act.add(n["name"])
    on_act = {x["ref"] for n in nets if n["name"] in act for x in n["nodes"]}
    out = set(act)
    for n in nets:
        refs = {x["ref"] for x in n["nodes"] if x["ref"] in kinds}
        if n["name"] in out or is_power(n["name"]) or len(refs) < 2 or refs & set(boards):
            continue
        if refs <= on_act and any(kinds.get(r) == "driver" for r in refs):
            out.add(n["name"])
    return out


def power_flow(nets, kinds, boards=(), extra=()):
    """Which part feeds each power net, walking from the batteries: a converter feeds its other rails; any other part
    on two rails (fuse, breaker, switch, shunt of a current sensor, jumper) passes power on to a rail of the same voltage.
    Returns ({net: feeding ref}, {net: distribution ref}): a distribution part (a rail, bus bar or terminal block on
    one rail only) is where the rest of that net is wired from."""
    rails, on = {}, {}
    for n in nets:
        if (is_power(n["name"]) or n["name"] in extra) and not is_ground(n["name"]):
            refs = list(dict.fromkeys(x["ref"] for x in n["nodes"] if x["ref"] in kinds))
            on[n["name"]] = refs
            for r in refs:
                rails.setdefault(r, []).append(n["name"])
    volt = lambda nm: voltage(nm)
    hub, queue = {}, []
    for r, rs in rails.items():
        if kinds.get(r) == "power_source":
            for nm in rs:
                if nm not in hub:
                    hub[nm] = r
                    queue.append(nm)
    for n in nets:  # a power_out pin also feeds its net (not a board's own regulator pin)
        if n["name"] in on and n["name"] not in hub:
            r = next((x["ref"] for x in n["nodes"] if x["type"] == "power_out" and x["ref"] in kinds and x["ref"] not in boards), None)
            if r and kinds.get(r) != "power_source" and len(rails.get(r, [])) == 1:
                hub[n["name"]] = r
                queue.append(n["name"])
    while queue:
        nm = queue.pop(0)
        for r in on[nm]:
            if r == hub.get(nm) or r in boards or len(rails[r]) < 2:
                continue
            for out in rails[r]:
                if out in hub:
                    continue
                conv = kinds.get(r) == "power_conversion"
                same = volt(out) == volt(nm) or (not volt(out) and not volt(nm))
                if conv or same:
                    hub[out] = r
                    queue.append(out)
    dist = {}
    for nm, refs in on.items():
        d = [r for r in refs if r != hub.get(nm) and len(rails[r]) == 1 and kinds.get(r) == "connector"]
        if len(d) == 1 and len(refs) > 2:
            dist[nm] = d[0]
    return hub, dist


def is_power(name):
    return bool(POWER.match(short_net(name)))


def is_ground(name):
    return voltage(name) == "0 V"


def preview(root, rel, model):
    """Components with suggestions, for the import form. After an import, the form opens the way it was saved:
    what was imported is ticked and points at its part, what was left out stays unticked."""
    comps, nets = read(root, rel)
    last = (model or {}).get("kicad") or {}
    skip = set(last.get("skip") or []) if last.get("file") == rel else set()
    done = {(p.get("attrs") or {}).get("kicad_ref") for p in ((model or {}).get("parts") or {}).values()} - {None}
    parts = (model or {}).get("parts", {})
    subs = (model or {}).get("subsystems", [])
    boards = [p for p in parts.values() if p.get("board")]
    by_ref = {(p.get("attrs") or {}).get("kicad_ref"): k for k, p in parts.items() if (p.get("attrs") or {}).get("kicad_ref")}
    mcus = {b["board"]: b.get("mcu", "") for b in (model or {}).get("boards", [])}
    used = {}
    for n in nets:
        for x in n["nodes"]:
            used[x["ref"]] = used.get(x["ref"], 0) + 1
    homes = {}
    for k, p in parts.items():
        if p.get("depth", 0) >= 2 and not p.get("board") and p.get("pkind") and len(k.split(".")) > 2:
            homes.setdefault(p["pkind"], {}).setdefault(k.split(".")[1], 0)
            homes[p["pkind"]][k.split(".")[1]] += 1
    kind_home = {kd: max(c, key=c.get) for kd, c in homes.items()}
    out, taken, claimed = [], set(), set(by_ref.values())
    for c in comps:
        target = by_ref.get(c["ref"], "")
        if not target and c["value"] and not PASSIVE.match(c["ref"]):  # a part already on the page with this part number
            v = c["value"].upper()
            target = next((k for k, p in parts.items() if p.get("depth", 0) >= 2 and not p.get("board") and not p.get("children")
                           and k not in claimed and not (p.get("attrs") or {}).get("kicad_ref")  # not one that is already another component
                           and v in " ".join(str(x) for x in (p.get("type"), p.get("doc"), (p.get("attrs") or {}).get("part_number")) if x).upper()), "")
        if not target:
            for b in boards:
                mcu = mcus.get(b["board"], "")
                if mcu and (mcu[:9].upper() in (c["value"] + c["part"]).upper()):
                    target = b["path"]
        sub = next((s for s in subs if s.lower() in (c["sheet"].lower(), c["ref"].lower())), "")
        if not sub and c["sheet"]:
            sub = next((s for s in subs if s.lower() in c["sheet"].lower()), "")
        name = ident(c["value"].lower())[:28].strip("_") if c["value"] and not PASSIVE.match(c["ref"]) else ident(c["ref"].lower())
        name = name if name not in taken else f"{name}_{c['ref'].lower()}"
        taken.add(name)
        import docmodel as _dm
        kind, why = _dm.guess_kind_why({"name": c["value"], "type": c["part"], "doc": c["lib"], "attrs": {"kicad_ref": c["ref"], "footprint": c["footprint"]}},
                                       (model or {}).get("kinds"))
        if not sub and kind_home.get(kind):  # where the project already keeps parts of this kind
            sub = kind_home[kind]
        if target:
            claimed.add(target)
        if target:  # already on the page: show where it is; changing subsystem or name moves it there
            segs = target.split(".")[1:]
            sub, name = segs[0], segs[-1]
            kind = (parts.get(target) or {}).get("pkind") or kind
        include = c["ref"] in done or (c["ref"] not in skip and not PASSIVE.match(c["ref"]) and used.get(c["ref"], 0) > 0)
        out.append({**c, "kind": kind, "why": why, "include": include, "target": target,
                    "subsystem": sub, "name": name, "pins": used.get(c["ref"], 0)})
    return {"file": rel, "components": out, "nets": len(nets), "power_nets": sum(1 for n in nets if is_power(n["name"])),
            "gnd": bool(last.get("gnd")) if last.get("file") == rel else False}
