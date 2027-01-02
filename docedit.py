"""
docedit.py - the page's editor for the system model (keel serve only).

Keeps these files in step, so nobody has to write SysML or TOML by hand:
    docs/model/model.toml            project name, subsystems, boards, ROS2 code folders
    docs/model/<name>_arch.sysml     parts, ports, connections, which computer runs which node,
                                     which part a requirement belongs to (rewritten in one fixed layout)
    docs/README.md                   the subsystem table (between SysKeel markers)
    .github/ISSUE_TEMPLATE/*.yml     the subsystem list of the idea and bug forms

Each operation changes an in-memory copy and returns the new file texts.
docserve shows them as a diff, with the model problems the change adds or fixes,
before anything is written or committed.
"""

import json
import os
import shutil
import re

import docmodel as dm


class EditError(Exception):
    pass


IDENT = re.compile(r"^[A-Za-z_]\w*$")
PREFIX = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
KEYWORDS = {"part", "port", "def", "connect", "to", "allocate", "satisfy", "by", "doc", "package", "import", "private",
            "public", "protected", "requirement", "attribute", "item", "action", "state", "alias", "comment", "metadata"}
SKIP_DIRS = {".git", "build", "install", "log", "Drivers", "Middlewares", "node_modules", "Debug", "Release", "__pycache__"}


# ================================================================ model.toml

def cfg_path(root):
    return os.path.join(root, "docs", "model", "model.toml")


def load_cfg(root):
    cfg = dm.load_config(root)
    if not cfg["subsystem"]:  # older repo: take the README table over on the first edit
        cfg["subsystem"] = [{"prefix": t[0], "name": t[1], "box": t[2]} for t in dm.subsystem_table(cfg, root)]
    return cfg


def _tq(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def cfg_text(cfg):
    out = ["# SysKeel model settings. Edited from the page (Setup). Hand edits are fine,",
           "# but the page rewrites this file in this layout.", "", "[project]", f"name = {_tq(cfg['project']['name'])}"]
    for s in cfg["subsystem"]:
        out += ["", "[[subsystem]]", f"prefix = {_tq(s['prefix'])}", f"name = {_tq(s.get('name', s['prefix']))}"]
        if s.get("about"):
            out.append(f"about = {_tq(s['about'])}")
        if s.get("box", True) is False:
            out.append("box = false      # requirements only: no box in the diagram")
        if s.get("deleted"):
            out.append("deleted = true   # kept so its requirement IDs are never reused")
    for i, a in enumerate(cfg.get("assembly", [])):
        out += ["", "[[assembly]]" + ("" if i else "   # physical units of the machine: tabs in the diagrams"), f"code = {_tq(a['code'])}", f"name = {_tq(a.get('name') or a['code'])}"]
    for b in cfg["board"]:
        out += ["", "[[board]]", f"name = {_tq(b['name'])}", f"ioc = {_tq(b['ioc'])}"]
        if b.get("def"):
            out.append(f"def = {_tq(b['def'])}")
    out += ["", "[ros]", "paths = [" + ", ".join(_tq(x) for x in cfg["ros"]["paths"]) + "]"]
    cc = cfg.get("cad") or {}
    if cc.get("file"):
        out += ["", "[cad]   # the 3D model shown in the 3D view", f"file = {_tq(cc['file'])}"]
    kc = cfg.get("kicad") or {}
    if kc.get("file"):
        out += ["", "[kicad]   # the last Import from KiCad: the file, and the components left out of it",
                f"file = {_tq(kc['file'])}", "skip = [" + ", ".join(_tq(x) for x in kc.get("skip", [])) + "]"]
        if kc.get("gnd"):
            out.append("gnd = true")
    bc = cfg.get("bom", {})
    if bc.get("columns") or bc.get("currency") or bc.get("rates"):
        out += ["", "[bom]"]
        if bc.get("columns"):
            out.append("columns = [" + ", ".join(_tq(x) for x in bc["columns"]) + "]")
        if bc.get("currency"):
            out.append(f"currency = {_tq(bc['currency'])}   # prices written without a currency are in this one")
        if bc.get("rates"):
            out.append("rates = { " + ", ".join(f"{k} = {float(v):g}" for k, v in bc["rates"].items()) + " }   # ringgit per unit")
        if bc.get("rates_date"):
            out.append(f"rates_date = {_tq(bc['rates_date'])}")
    for e in cfg.get("bom_item", []):
        out += ["", "[[bom_item]]"] + [f"{k} = {_tq(v)}" for k, v in e.items()]
    for k in cfg.get("kind", []):
        out += ["", "[[kind]]", f"key = {_tq(k['key'])}", f"label = {_tq(k.get('label', k['key']))}", f"group = {_tq(k.get('group', 'structure'))}",
                f"color = {_tq(k.get('color', 'grey'))}"]
        if k.get("words"):
            out.append("words = [" + ", ".join(_tq(w) for w in k["words"]) + "]   # names containing these get this kind on import")
    return "\n".join(out) + "\n"


def adopt(cfg, A):
    """Top-level parts of a hand-written arch file that model.toml does not list yet become subsystems."""
    known = {s["prefix"] for s in cfg["subsystem"]}
    for c in A["top"]["parts"]:
        if c["name"] not in known and PREFIX.match(c["name"]):
            cfg["subsystem"].append({"prefix": c["name"], "name": c.get("doc") or c["name"]})


def active(cfg):
    return [s for s in cfg["subsystem"] if not s.get("deleted")]


def board_def(b):
    return b.get("def") or re.sub(r"\W", "_", b["name"]).upper()


# ================================================================ arch file

def arch_path(root, cfg):
    return os.path.join(root, "docs", "model", f"{cfg['project']['name']}_arch.sysml")


def _clean(p):
    return {"name": p["name"], "type": p.get("type"), "doc": p.get("doc", ""), "attrs": dict(p.get("attrs", {})),
            "ports": [{"name": q["name"], "type": q["type"], "conj": q["conj"], "attrs": dict(q.get("attrs", {}))} for q in p.get("ports", [])],
            "parts": [_clean(c) for c in p.get("parts", [])]}


def load_arch(root, cfg):
    """The arch file as one tree plus flat lists; every path is relative to the robot part."""
    path = arch_path(root, cfg)
    if os.path.exists(path):
        a = dm.Parser(open(path, encoding="utf-8").read(), os.path.relpath(path, root)).parse()
    else:
        a = {"port_defs": {}, "part_defs": {}, "parts": [], "allocations": [], "satisfies": [], "actions": [], "items": []}
    if len(a["parts"]) > 1:
        raise EditError(f"{os.path.relpath(path, root)} has {len(a['parts'])} top-level parts; the page needs exactly one (the robot)")
    top = a["parts"][0] if a["parts"] else {"name": cfg["project"]["name"], "type": None, "parts": [], "ports": [],
                                            "connects": [], "doc": ""}
    tn = top["name"]
    rel = lambda segs: segs[1:] if segs and segs[0] == tn else segs
    connects = []  # [a, b, attrs]

    def walk(p, prefix):
        for c in p.get("connects", []):
            ends = [c["a"][1:] if c["a"][0] == tn else prefix + c["a"], c["b"][1:] if c["b"][0] == tn else prefix + c["b"]]
            connects.append(ends + [dict(c.get("attrs", {}))])
        for ch in p["parts"]:
            walk(ch, prefix + [ch["name"]])
    walk(top, [])
    return {"top": _clean(top), "connects": connects,
            "port_defs": {k: {"super": v.get("super"), "doc": v.get("doc", "")} for k, v in a["port_defs"].items()},
            "part_defs": {k: _clean(v) for k, v in a["part_defs"].items()},
            "allocs": [[x["what"], rel(x["to"])] for x in a["allocations"]],
            "sats": [[x["req"], rel(x["by"])] for x in a["satisfies"]],
            "acts": [{"name": x["name"], "doc": x.get("doc", ""), "out": x["out"], "in": x["in"]} for x in a.get("actions", [])],
            "items": [{"topic": x["topic"], "type": x["type"]} for x in a.get("items", [])]}


def q(s):
    return s if IDENT.match(s) and s not in KEYWORDS else "'" + s.replace("'", "") + "'"


def q_any(s):
    """Topic and message type names always quoted: they hold / and ."""
    return "'" + str(s).replace("'", "") + "'"


def _val(v):
    return " ".join(str(v).replace('"', "'").split())


def _doc(s):
    return " ".join(s.replace("*/", "* /").split())


def arch_text(A, cfg):
    name = cfg["project"]["name"]
    top = A["top"]
    path = lambda segs: ".".join(q(x) for x in segs)
    o = [f"// {name} architecture. Edited from the SysKeel page (System, Electrical and Power views). Hand edits are fine,",
         f"// but the page rewrites this file in this layout. Boards and their ports come from {name}_facts.sysml.",
         f"package {q(name + '_arch')} {{", f"    private import {q(name + '_facts')}::*;"]
    if A["port_defs"]:
        o.append("")
        for n, d in A["port_defs"].items():
            sup = f" :> {q(d['super'])}" if d.get("super") else ""
            o.append(f"    port def {q(n)}{sup}" + (f" {{ doc /* {_doc(d['doc'])} */ }}" if d.get("doc") else ";"))

    def attr_lines(a, ind):
        return [f'{ind}attribute {q(k)} = "{_val(v)}";' for k, v in (a or {}).items()]

    def port_lines(p, ind):
        out = []
        for x in p["ports"]:
            head = f"{ind}port {q(x['name'])} : {'~' if x['conj'] else ''}{q(x['type'])}"
            al = attr_lines(x.get("attrs"), ind + "    ")
            out += [head + " {"] + al + [f"{ind}}}"] if al else [head + ";"]
        return out

    for n, d in A["part_defs"].items():
        o += ["", f"    part def {q(n)} {{"] + ([f"        doc /* {_doc(d['doc'])} */"] if d["doc"] else []) + attr_lines(d.get("attrs"), "        ") + port_lines(d, "        ") + ["    }"]

    def part_lines(p, ind):
        head = f"{ind}part {q(p['name'])}" + (f" : {q(p['type'])}" if p["type"] else "")
        body = ([f"{ind}    doc /* {_doc(p['doc'])} */"] if p["doc"] else []) + attr_lines(p.get("attrs"), ind + "    ") + port_lines(p, ind + "    ")
        for ch in p["parts"]:
            body += part_lines(ch, ind + "    ")
        return [head + " {"] + body + [f"{ind}}}"] if body else [head + ";"]

    order = [s["prefix"] for s in cfg["subsystem"]]
    kids = sorted(top["parts"], key=lambda p: order.index(p["name"]) if p["name"] in order else len(order))
    o += ["", f"    part {q(top['name'])} {{"] + ([f"        doc /* {_doc(top['doc'])} */"] if top["doc"] else [])
    for ch in kids:
        o += part_lines(ch, "        ")
    if A["connects"]:
        o.append("")
        for a, b, at in A["connects"]:
            al = attr_lines(at, "            ")
            o += [f"        connect {path(a)} to {path(b)}" + (" {" if al else ";")] + (al + ["        }"] if al else [])
    o.append("    }")
    if A["allocs"]:
        o.append("")
        o += [f"    allocate {'::'.join(q(x) for x in w)} to {path([top['name']] + t)};" for w, t in A["allocs"]]
    if A["sats"]:
        o.append("")
        o += [f"    satisfy {q(r)} by {path([top['name']] + b)};" for r, b in A["sats"]]
    if A.get("acts") or A.get("items"):
        o += ["", "    // ROS2 plan: nodes and the topics they publish (out) and subscribe to (in), drawn on the page.",
              "    // A node with the same name in the code is the same node; the page shows what is planned but not built."]
        for a in A["acts"]:
            body = ([f"        doc /* {_doc(a['doc'])} */"] if a.get("doc") else []) + \
                [f"        {io} item {q_any(x['topic'])}" + (f" : {q_any(x['type'])}" if x.get("type") else "") + ";" for io in ("out", "in") for x in a[io]]
            o += [f"    action {q(a['name'])} {{"] + body + ["    }"] if body else [f"    action {q(a['name'])};"]
        o += [f"    item {q_any(x['topic'])}" + (f" : {q_any(x['type'])}" if x.get("type") else "") + ";" for x in A.get("items", [])]
    o.append("}")
    return "\n".join(o) + "\n"


# ---------------------------------------------------------------- tree helpers

def node(A, segs):
    """Part at segs (relative to the robot), or None."""
    p = A["top"]
    for s in segs:
        p = next((c for c in p["parts"] if c["name"] == s), None)
        if p is None:
            return None
    return p


def under(end, prefix):
    return end[:len(prefix)] == prefix


def _layout_renamed(root, top, renames):
    """A renamed part keeps its place in the diagrams: (path, text) of layout.json with the new names, or None."""
    path = os.path.join(root, "docs", "model", "layout.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    before = json.dumps(data, sort_keys=True)
    for old, new in renames:
        o, n = ".".join([top, *old]), ".".join([top, *new])
        data = {v: {n + k[len(o):] if k == o or k.startswith(o + ".") else k: xy for k, xy in pos.items()} if isinstance(pos, dict) else pos
                for v, pos in data.items()}
    return None if json.dumps(data, sort_keys=True) == before else (path, json.dumps(data, indent=1, sort_keys=True) + "\n")


def rename_refs(A, old, new):
    A.setdefault("renamed", []).append((list(old), list(new)))
    for c in A["connects"]:
        for i in (0, 1):
            if under(c[i][:-1], old):
                c[i] = new + c[i][len(old):]
    for lst in (A["allocs"], A["sats"]):
        for x in lst:
            if under(x[1], old):
                x[1] = new + x[1][len(old):]


def drop_refs(A, segs, port=None):
    """Remove connections (and, for a whole part, allocations and requirement links) that use it."""
    gone = []
    keep = []
    for c in A["connects"]:
        a, b = c[0], c[1]
        hit = (a[:-1] == segs and a[-1] == port) or (b[:-1] == segs and b[-1] == port) if port else \
            under(a[:-1], segs) or under(b[:-1], segs)
        (gone.append(f"connection {'.'.join(a)} ↔ {'.'.join(b)}") if hit else keep.append(c))
    A["connects"] = keep
    if port is None:
        for key, label in (("allocs", "ROS node {0} runs here"), ("sats", "requirement {0} belongs here")):
            kept = []
            for x in A[key]:
                if under(x[1], segs):
                    gone.append(label.format(x[0][-1] if key == "allocs" else x[0]))
                else:
                    kept.append(x)
            A[key] = kept
    return gone


def split_path(top, full):
    segs = [x for x in str(full or "").split(".") if x]
    return segs[1:] if segs and segs[0] == top else segs


def check_name(name, what):
    name = str(name or "").strip()
    if not IDENT.match(name) or name in KEYWORDS:
        raise EditError(f"{what}: use letters, digits and _ only, starting with a letter (e.g. imu, left_motor)")
    return name


def port_types(A):
    out = [{"name": k, "kind": v[0], "meaning": v[1], "custom": False} for k, v in dm.PORT_DEFS.items()]
    out += [{"name": k, "kind": k, "meaning": dm.KIND_MEANING[k], "custom": False} for k in dm.KINDS]
    for k, d in A["port_defs"].items():
        out.append({"name": k, "kind": dm._kind_of(k, A["port_defs"]) or "Signal", "meaning": d.get("doc") or k, "custom": True})
    return out


def ensure_boxes(cfg, A):
    """One empty part per subsystem that has a box; drop empty boxes of removed subsystems."""
    names = [c["name"] for c in A["top"]["parts"]]
    boxed = [s["prefix"] for s in active(cfg) if s.get("box", True)]
    for s in boxed:
        if s not in names:
            A["top"]["parts"].append({"name": s, "type": None, "doc": "", "ports": [], "parts": []})
    known = {s["prefix"] for s in cfg["subsystem"]}
    A["top"]["parts"] = [c for c in A["top"]["parts"] if c["name"] in boxed or c["name"] not in known
                         or c["parts"] or c["ports"]]


# ================================================================ generated parts of README and issue forms

MARK_A, MARK_B = "<!-- syskeel:subsystems (edit on the page: Setup) -->", "<!-- /syskeel:subsystems -->"


def readme_text(text, cfg):
    rows = ["| Prefix | Subsystem |", "|---|---|"] + [f"| {s['prefix']} | {s.get('name', '')}{'' if s.get('box', True) else ' (requirements only)'} |"
                                                    for s in active(cfg)]
    block = "\n".join([MARK_A] + rows + [MARK_B])
    text = text.replace("doc-kit:subsystems", "syskeel:subsystems")  # projects set up before the rename
    if MARK_A in text and MARK_B in text:
        return re.sub(re.escape(MARK_A) + r".*?" + re.escape(MARK_B), lambda m: block, text, count=1, flags=re.S)
    lines = text.splitlines()
    head = next((i for i, l in enumerate(lines) if l.strip() == "| Prefix | Subsystem |"), None)
    if head is None:
        return text
    end = head + 1
    while end < len(lines) and lines[end].strip().startswith("|"):
        end += 1
    return "\n".join(lines[:head] + block.splitlines() + lines[end:]) + "\n"


def template_text(text, cfg):
    labels = [s["prefix"].lower() for s in active(cfg)] or ["general"]
    return re.sub(r"(id:\s*subsystem.*?options:\s*)\[[^\]]*\]", lambda m: m.group(1) + "[" + ", ".join(labels) + "]",
                  text, count=1, flags=re.S)


def synced_files(root, cfg):
    out = []
    targets = [(os.path.join(root, "docs", "README.md"), readme_text)] + \
              [(os.path.join(root, ".github", "ISSUE_TEMPLATE", f), template_text) for f in ("idea.yml", "bug.yml")]
    for path, fn in targets:
        if os.path.exists(path):
            out.append((path, fn(open(path, encoding="utf-8").read(), cfg)))
    return out


# ================================================================ what the Setup page offers

def scan_repo(root, cfg):
    used = {os.path.normpath(b["ioc"]) for b in cfg["board"]}
    iocs, ros = [], []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        relb = os.path.relpath(base, root)
        relb = "" if relb == "." else relb
        low = relb.lower().replace(os.sep, "/")
        note = "library code" if "micro_ros" in low or "utils" in low.split("/") else "legacy" if "legacy" in low.split("/") else ""
        for f in sorted(files):
            if f.endswith(".ioc"):
                rp = os.path.join(relb, f)
                src = os.path.join(os.path.dirname(rp), "Core", "Src")
                iocs.append({"path": rp, "note": "sample project" if f.startswith("sample") else note,
                             "used": os.path.normpath(rp) in used, "src": src if os.path.isdir(os.path.join(root, src)) else ""})
        if "package.xml" in files or "setup.py" in files and relb:
            ros.append({"path": relb, "note": note or "ROS2 package"})
        if relb.endswith(os.path.join("Core", "Src")):
            ros.append({"path": relb, "note": note or "STM32 code (micro-ROS)"})
        if os.path.dirname(relb) in ("software", "src", os.path.join("ros2_ws", "src")) and relb:
            if not any(r["path"] == relb for r in ros):
                ros.append({"path": relb, "note": note or "folder"})
    return iocs, ros


def setup_info(root, model):
    cfg = load_cfg(root)
    A = load_arch(root, cfg)
    adopt(cfg, A)
    iocs, ros = scan_repo(root, cfg)
    reqs = model.get("requirements", []) if model else []
    parts = model.get("parts", {}) if model else {}
    top = model.get("top") if model else None
    subs = []
    for s in cfg["subsystem"]:
        box = parts.get(f"{top}.{s['prefix']}") if top else None
        subs.append({"prefix": s["prefix"], "name": s.get("name", ""), "about": s.get("about", ""), "box": s.get("box", True),
                     "deleted": bool(s.get("deleted")),
                     "reqs": sum(1 for r in reqs if r["prefix"] == s["prefix"] and r["status"] != "Deleted"),
                     "parts": len(box["children"]) if box else 0})
    boards = []
    for b in cfg["board"]:
        where = [k for k, p in parts.items() if p.get("type") == board_def(b)]
        boards.append({"name": b["name"], "ioc": b["ioc"], "def": board_def(b), "placed": where})
    pages = any(os.path.exists(os.path.join(root, ".github", "workflows", f)) for f in ("syskeel-pages.yml", "doc-kit-pages.yml"))
    return {"project": cfg["project"]["name"], "subsystems": subs, "boards": boards, "ros_paths": cfg["ros"]["paths"],
            "ioc_candidates": iocs, "ros_candidates": ros, "port_types": port_types(A), "library": library_info(root),
            "pages": pages, "bom_items": cfg.get("bom_item", [])}


# ================================================================ operations

def _bool(v, default=True):
    if v is None or v == "":
        return default
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "on", "yes")


def _req_ids(root, prefix, live_only=False):
    rows = dm._table(os.path.join(root, "docs", "requirements.md"), dm.REQ_HEADER)
    return [r[0] for r in rows if r and r[0].rsplit("-", 1)[0] == prefix and (not live_only or (len(r) > 4 and r[4] != "Deleted"))]


def op_subsystem(cfg, A, f, ctx):
    root = ctx["root"]
    orig = str(f.get("orig") or "").strip()
    prefix = str(f.get("prefix") or "").strip().upper()
    name = str(f.get("name") or "").strip()
    if not PREFIX.match(prefix):
        raise EditError("Prefix: 2 to 6 capital letters or digits, starting with a letter (e.g. CTRL, PWR, COMM)")
    if prefix == "FM":
        raise EditError("FM is used for fault rows (FM-001). Pick another prefix.")
    if not name:
        raise EditError("Name is required (e.g. Control, Power, Communications)")
    box = _bool(f.get("box"))
    other = next((s for s in cfg["subsystem"] if s["prefix"] == prefix and s["prefix"] != orig), None)
    if other:
        raise EditError(f"{prefix} already exists" + (" (deleted: restore it instead, so its old IDs are not reused)" if other.get("deleted") else ""))
    if not orig:
        cfg["subsystem"].append({"prefix": prefix, "name": name, "about": str(f.get("about") or "").strip(), "box": box})
        return f"add subsystem {prefix}", []
    s = next((x for x in cfg["subsystem"] if x["prefix"] == orig), None)
    if s is None:
        raise EditError(f"no subsystem {orig}")
    part = node(A, [orig])
    if prefix != orig:
        used = _req_ids(root, orig)
        if used:
            raise EditError(f"{len(used)} requirement(s) use {orig}- IDs ({', '.join(used[:4])}{'…' if len(used) > 4 else ''}). "
                            f"Requirement IDs never change, so this prefix stays; change the name instead.")
        if part:
            part["name"] = prefix
            rename_refs(A, [orig], [prefix])
    if not box and s.get("box", True) and part and (part["parts"] or part["ports"]):
        raise EditError(f"{orig} still has parts ({', '.join(c['name'] for c in part['parts'])}). Move or delete them first.")
    s.update({"prefix": prefix, "name": name, "about": str(f.get("about") or "").strip(), "box": box})
    return f"edit subsystem {prefix}", []


def op_subsystem_delete(cfg, A, f, ctx):
    prefix = str(f.get("prefix") or "")
    s = next((x for x in cfg["subsystem"] if x["prefix"] == prefix), None)
    if s is None:
        raise EditError(f"no subsystem {prefix}")
    live = _req_ids(ctx["root"], prefix, live_only=True)
    if live:
        raise EditError(f"{prefix} has requirements that are not deleted ({', '.join(live[:5])}{'…' if len(live) > 5 else ''}). "
                        f"Mark them deleted first, or keep the subsystem.")
    part = node(A, [prefix])
    if part and (part["parts"] or part["ports"]):
        raise EditError(f"{prefix} still has parts ({', '.join(c['name'] for c in part['parts'])}). Move or delete them first.")
    if _req_ids(ctx["root"], prefix):
        s["deleted"] = True
        return f"mark subsystem {prefix} deleted", [f"{prefix} is kept as deleted because old requirement IDs use it; it is hidden everywhere else."]
    cfg["subsystem"].remove(s)
    A["top"]["parts"] = [c for c in A["top"]["parts"] if c["name"] != prefix]
    return f"remove subsystem {prefix}", []


def _with_assembly(p, code):
    """Every part whose own detail says it is in this assembly."""
    for c in p["parts"]:
        if (c.get("attrs") or {}).get("assembly") == code:
            yield c
        yield from _with_assembly(c, code)


def op_assembly(cfg, A, f, ctx):
    """A physical unit (base, arm, drill): a tab in the diagrams. Parts say which one they are in with the detail 'assembly'."""
    orig, code, name = str(f.get("orig") or "").strip(), str(f.get("code") or "").strip().upper(), str(f.get("name") or "").strip()
    if not PREFIX.match(code):
        raise EditError("Code: 2 to 6 capital letters or digits, starting with a letter (e.g. BASE, ARM, DRL)")
    items = cfg.setdefault("assembly", [])
    if any(a["code"] == code and code != orig for a in items):
        raise EditError(f"{code} already exists")
    if not orig:
        items.append({"code": code, "name": name or code})
        return f"add assembly {code}", []
    a = next((x for x in items if x["code"] == orig), None)
    if a is None:
        raise EditError(f"no assembly {orig}")
    if code != orig:
        for p in _with_assembly(A["top"], orig):
            p["attrs"]["assembly"] = code
    a.update({"code": code, "name": name or code})
    return f"edit assembly {code}", []


def op_assembly_delete(cfg, A, f, ctx):
    code, items = str(f.get("code") or ""), cfg.get("assembly", [])
    a = next((x for x in items if x["code"] == code), None)
    if a is None:
        raise EditError(f"no assembly {code}")
    if a is items[0] and len(items) > 1:
        raise EditError(f"{code} is the first assembly: parts without one count as part of it. Rename it instead.")
    held = [p["name"] for p in _with_assembly(A["top"], code)]
    if held and len(items) > 1:
        raise EditError(f"{code} still has parts ({', '.join(held[:6])}{'…' if len(held) > 6 else ''}). Move them to another assembly first.")
    for p in _with_assembly(A["top"], code):
        p["attrs"].pop("assembly")
    items.remove(a)
    return f"remove assembly {code}", []


def op_subsystem_restore(cfg, A, f, ctx):
    s = next((x for x in cfg["subsystem"] if x["prefix"] == f.get("prefix")), None)
    if s is None:
        raise EditError("no such subsystem")
    s.pop("deleted", None)
    return f"restore subsystem {s['prefix']}", []


def op_subsystem_move(cfg, A, f, ctx):
    lst = cfg["subsystem"]
    i = next((k for k, x in enumerate(lst) if x["prefix"] == f.get("prefix")), None)
    if i is None:
        raise EditError("no such subsystem")
    j = i + (1 if str(f.get("dir")) in ("1", "down") else -1)
    if not 0 <= j < len(lst):
        raise EditError("already at the end")
    lst[i], lst[j] = lst[j], lst[i]
    return f"move subsystem {lst[j]['prefix']}", []


def op_board(cfg, A, f, ctx):
    root = ctx["root"]
    orig = str(f.get("orig") or "").strip()
    ioc = os.path.normpath(str(f.get("ioc") or "").strip().strip("/"))
    full = os.path.join(root, ioc)
    if not ioc.endswith(".ioc") or not os.path.isfile(full):
        raise EditError(f"{ioc or 'the .ioc file'} does not exist. Pick the board's .ioc file (each board needs its own).")
    if any(os.path.normpath(b["ioc"]) == ioc and b["name"] != orig for b in cfg["board"]):
        raise EditError(f"{ioc} is already used by another board")
    if orig:
        b = next((x for x in cfg["board"] if x["name"] == orig), None)
        if b is None:
            raise EditError(f"no board {orig}")
        b["ioc"] = ioc
        try:
            dm.parse_ioc(full, b)
        except Exception as e:
            raise EditError(f"could not read {ioc}: {e}")
        return f"board {orig} uses {os.path.basename(ioc)}", []
    name = check_name(f.get("name"), "Board name")
    sub = str(f.get("subsystem") or "")
    if sub not in [s["prefix"] for s in active(cfg) if s.get("box", True)]:
        raise EditError("Pick the subsystem the board sits in (add subsystems first)")
    if any(b["name"] == name for b in cfg["board"]):
        raise EditError(f"a board called {name} already exists")
    dfn = re.sub(r"\W", "_", name).upper()
    if dfn in A["part_defs"] or any(board_def(b) == dfn for b in cfg["board"]) or dfn in dm.PORT_DEFS:
        raise EditError(f"the name {name} clashes with an existing type ({dfn}); pick another")
    b = {"name": name, "ioc": ioc}
    try:
        facts = dm.parse_ioc(full, b)
    except Exception as e:
        raise EditError(f"could not read {ioc}: {e}")
    cfg["board"].append(b)
    ensure_boxes(cfg, A)
    box = node(A, [sub])
    notes = []
    was = next((c for c in box["parts"] if c["name"] == name), None)
    if was is None:
        box["parts"].append({"name": name, "type": dfn, "doc": "", "ports": [], "parts": []})
    elif was["type"] or was["parts"]:
        raise EditError(f"{sub} already has a part called {name}")
    else:  # a part drawn before its .ioc existed: it becomes the board, and wires to ports of the same name stay
        have = {q["name"] for q in facts["ports"]}
        was["type"] = dfn
        was["ports"] = [q for q in was["ports"] if q["name"] not in have]
        notes.append(f"{sub}.{name} is now this board; its wires stay")
    src = os.path.join(os.path.dirname(ioc), "Core", "Src")
    if _bool(f.get("scan"), False) and os.path.isdir(os.path.join(root, src)) and src not in cfg["ros"]["paths"]:
        cfg["ros"]["paths"].append(src)
        notes.append(f"{src} added to the ROS2 code folders")
    return f"add board {name} ({os.path.basename(ioc)}) to {sub}", notes


def _remove_part(A, segs):
    parent = node(A, segs[:-1])
    parent["parts"] = [c for c in parent["parts"] if c["name"] != segs[-1]]


def _paths_of_type(A, typ, p=None, prefix=()):
    p = p or A["top"]
    out = []
    for c in p["parts"]:
        if c["type"] == typ:
            out.append(list(prefix) + [c["name"]])
        out += _paths_of_type(A, typ, c, tuple(prefix) + (c["name"],))
    return out


def op_board_remove(cfg, A, f, ctx):
    b = next((x for x in cfg["board"] if x["name"] == f.get("name")), None)
    if b is None:
        raise EditError("no such board")
    cfg["board"].remove(b)
    gone = []
    for segs in _paths_of_type(A, board_def(b)):
        gone += [f"part {'.'.join(segs)}"] + drop_refs(A, segs)
        _remove_part(A, segs)
    return f"remove board {b['name']}", [f"also removes {g}" for g in gone]


def op_ros_paths(cfg, A, f, ctx):
    paths = []
    for x in f.get("paths") or []:
        x = os.path.normpath(str(x).strip().strip("/"))
        if not x or x == ".":
            continue
        if not os.path.exists(os.path.join(ctx["root"], x)):
            raise EditError(f"{x} does not exist in the project")
        if x not in paths:
            paths.append(x)
    cfg["ros"]["paths"] = paths
    return "ROS2 code folders", []


def op_port_type(cfg, A, f, ctx):
    name = check_name(f.get("name"), "Type name")
    if name in dm.PORT_DEFS or name in dm.KINDS or name in A["port_defs"]:
        raise EditError(f"{name} already exists")
    kind = f.get("kind")
    if kind not in dm.KINDS:
        raise EditError("Kind must be Signal, Power or Mechanical")
    A["port_defs"][name] = {"super": kind, "doc": str(f.get("meaning") or "").strip()}
    return f"add port type {name}", []


def _ports_using(A, typ, p=None):
    p = p or A["top"]
    n = sum(1 for x in p["ports"] if x["type"] == typ)
    return n + sum(_ports_using(A, typ, c) for c in p["parts"])


def op_port_type_delete(cfg, A, f, ctx):
    name = f.get("name")
    if name not in A["port_defs"]:
        raise EditError("only port types you added can be deleted")
    n = _ports_using(A, name) + sum(1 for d in A["part_defs"].values() for x in d["ports"] if x["type"] == name)
    if n:
        raise EditError(f"{n} port(s) use {name}. Change them first.")
    del A["port_defs"][name]
    return f"delete port type {name}", []


def _attrs(rows):
    """[{key, value}] or {key: value} from the page -> {key: value}; keys become identifiers."""
    if isinstance(rows, dict):
        rows = [{"key": k, "value": v} for k, v in rows.items()]
    out = {}
    for r in rows or []:
        k = re.sub(r"\W+", "_", str(r.get("key") or "").strip().lower()).strip("_")
        v = " ".join(str(r.get("value") or "").split())
        if k and v:
            if not IDENT.match(k):
                k = "f_" + k
            out[k] = v
    return out


def _ports_from_form(rows, known_types, old, inherited=()):
    """inherited: names of ports that come from the part's type or .ioc; a row with such a name
    only stores details (attributes) for that port, and is dropped when it has none."""
    out, seen, renames = [], set(), []
    for r in rows or []:
        nm = str(r.get("name") or "").strip()
        if not nm:
            continue
        if nm in inherited:
            if _attrs(r.get("attrs")):
                out.append({"name": nm, "type": str(r.get("type") or ""), "conj": False, "attrs": _attrs(r.get("attrs"))})
            seen.add(nm)
            continue
        nm = check_name(nm, f"Port {nm}")
        if nm in seen:
            raise EditError(f"two ports are called {nm}")
        seen.add(nm)
        typ = str(r.get("type") or "")
        if typ not in known_types:
            raise EditError(f"port {nm}: pick a type")
        was = str(r.get("was") or "")
        prev = next((x for x in old if x["name"] == was), None)
        at = _attrs(r.get("attrs"))
        if prev and (prev.get("attrs") or {}).get("kicad") and "kicad" not in at:  # the import's marker, not shown in the form
            at["kicad"] = prev["attrs"]["kicad"]
        out.append({"name": nm, "type": typ, "conj": prev["conj"] if prev and prev["type"] == typ else False, "attrs": at})
        if prev and was != nm:
            renames.append((was, nm))
    kept = {r for r in (str(x.get("was") or "") for x in rows or []) if r} | set(inherited)
    removed = [x["name"] for x in old if x["name"] not in kept]
    return out, renames, removed


def _is_board(cfg, p):
    return bool(p and p["type"] and any(board_def(b) == p["type"] for b in cfg["board"]))


def _wire_rows(A, f, ctx, path, ports):
    """Ports of the form with a "Connects to": wire each to the port picked there."""
    tn, notes = A["top"]["name"], []
    for r in f.get("ports") or []:
        to, nm = str(r.get("to") or ""), str(r.get("name") or "").strip()
        q = next((x for x in ports if x["name"] == nm), None)
        if not to or q is None:
            continue
        far, _, qa = _model_port(ctx, to)
        if not dm.fits(qa["type"], q["type"]):
            raise EditError(f"port {nm} is {q['type']}, but {qa['name']} is {qa['type']}. Pick the same type, or leave it not connected.")
        a, b = split_path(tn, far) + [qa["name"]], path + [nm]
        if a[:-1] == path:
            raise EditError("A part cannot be wired to itself")
        if any(sorted([c[0], c[1]]) == sorted([a, b]) for c in A["connects"]):
            continue
        q["conj"] = not qa["conj"]
        volts = (qa.get("attrs") or {}).get("voltage")
        if volts and qa.get("kind") == "Power":
            q.setdefault("attrs", {}).setdefault("voltage", volts)
        A["connects"].append([a, b, {}])
        notes.append(f"connects {nm} to {'.'.join(a)}")
    return notes


def _from_bom_item(cfg, pick, attrs):
    """An extra item of the BOM becomes a part of the diagram: it leaves the extra items, so it is not counted twice."""
    items, i = cfg.get("bom_item") or [], int(pick.get("index", -1))
    if not 0 <= i < len(items) or items[i].get("item") != pick.get("item"):
        raise EditError("that BOM item changed meanwhile; reload")
    it = items[i]
    n, have, got = int(dm.num(attrs.get("quantity")) or 1), dm.num(it.get("qty")) or 1, int(dm.num(it.get("bom_got")) or 0)
    lent, take = dm.borrowed(it.get("bom_borrowed")), min(n, got)  # those on the project already go first, yours before borrowed
    mine, moved = min(take, got - sum(lent.values())), {}
    for who in list(lent):
        k = min(lent[who], take - mine - sum(moved.values()))
        if k > 0:
            moved[who], lent[who] = k, lent[who] - k
    say = lambda d: ", ".join(f"{k} {who}" for who, k in d.items() if k)
    attrs.update({k: v for k, v in (("bom_got", str(take) if take else ""), ("bom_borrowed", say(moved))) if v})
    if have <= n:
        del items[i]
        return [f"{pick['item']} leaves the extra items of the BOM"]
    left = {"qty": f"{have - n:g}", "bom_got": str(got - take) if got > take else "", "bom_borrowed": say(lent)}
    for k, v in left.items():
        it.pop(k, None)
        if v:
            it[k] = v
    return [f"{left['qty']} of {pick['item']} stay extra in the BOM"]


def _plug(cfg, f, attrs, old=None):
    """The connector of a wire: taken from stock, from the extra items of the BOM, or the same one as before."""
    for k in [k for k in attrs if k.startswith("bom_")]:
        del attrs[k]
    if not attrs.get("connector"):
        return []
    if f.get("bom_item"):
        items, i = cfg.get("bom_item") or [], int(f["bom_item"].get("index", -1))
        was = dict(items[i]) if 0 <= i < len(items) else {}
        notes = _from_bom_item(cfg, f["bom_item"], attrs)
        attrs.update({f"bom_{k}": v for k, v in was.items() if k not in ("item", "qty", "part_number", "bom_got", "bom_borrowed") and v})
        return notes
    if f.get("connector_got"):
        g = f["connector_got"]
        who = " ".join(str(g.get("owner") or "").replace(",", " ").split())
        new = {"bom_got": "1", "bom_borrowed": f"1 {who}" if who else "", "bom_unit_cost": str(g.get("price") or ""), "bom_link": str(g.get("link") or "")}
        attrs.update({k: v for k, v in new.items() if v})
    elif old and old.get("connector") == attrs["connector"]:
        attrs.update({k: v for k, v in old.items() if k.startswith("bom_")})
    return []


def op_part(cfg, A, f, ctx):
    tn = A["top"]["name"]
    orig = split_path(tn, f.get("orig"))
    parent = split_path(tn, f.get("parent"))
    if not str(f.get("name") or "").strip():
        raise EditError("Give the part a name")
    name = check_name(f.get("name"), "Part name")
    pnode = node(A, parent) if parent else None
    if pnode is None:
        raise EditError("Pick where the part goes: a subsystem, or a part to put it inside")
    if _is_board(cfg, pnode):
        raise EditError("A board cannot hold other parts. Put the part in the board's subsystem instead.")
    if orig and under(parent, orig):
        raise EditError("A part cannot go inside itself")
    known = {t["name"] for t in port_types(A)}
    new_path = parent + [name]
    where = ".".join(parent)
    notes = []
    if not orig:
        if any(c["name"] == name for c in pnode["parts"]):
            raise EditError(f"{where} already has a part called {name}")
        ports, _, _ = _ports_from_form(f.get("ports"), known, [])
        attrs = _attrs(f.get("attrs"))
        if f.get("bom_item"):
            notes += _from_bom_item(cfg, f["bom_item"], attrs)
        pnode["parts"].append({"name": name, "type": None, "doc": str(f.get("doc") or "").strip(), "ports": ports, "parts": [],
                               "attrs": attrs})
        notes += _wire_rows(A, f, ctx, new_path, ports)
        return f"add part {'.'.join(new_path)}", notes
    if len(orig) < 2:
        raise EditError("Subsystems are edited in Setup")
    p = node(A, orig)
    if p is None:
        raise EditError(f"no part {'.'.join(orig)}")
    if new_path != orig:
        if any(c["name"] == name for c in pnode["parts"]):
            raise EditError(f"{where} already has a part called {name}")
        _remove_part(A, orig)
        p["name"] = name
        pnode["parts"].append(p)
        rename_refs(A, orig, new_path)
        notes.append(f"connections and links now point to {'.'.join(new_path)}")
    p["doc"] = str(f.get("doc") or "").strip()
    if "attrs" in f:
        ref = {k: v for k, v in (p.get("attrs") or {}).items() if k == "kicad_ref"}  # the import's marker, not shown in the form
        p["attrs"] = {**ref, **_attrs(f.get("attrs"))}
        if f.get("bom_item"):
            notes += _from_bom_item(cfg, f["bom_item"], p["attrs"])
    if "ports" in f:  # a part's own ports (a board or typed part keeps the ports of its type as well)
        mp = ((ctx["model"] or {}).get("parts") or {}).get(f"{tn}.{'.'.join(orig)}") or {}
        inherited = {q["name"] for q in mp.get("ports", []) if not q.get("own") and not q.get("missing")}
        ports, renames, removed = _ports_from_form(f.get("ports"), known, p["ports"], inherited)
        for old_n, new_n in renames:
            for c in A["connects"]:
                for i in (0, 1):
                    if c[i][:-1] == new_path and c[i][-1] == old_n:
                        c[i] = new_path + [new_n]
        for r in removed:
            notes += [f"also removes {g}" for g in drop_refs(A, new_path, r)]
        p["ports"] = ports
        notes += _wire_rows(A, f, ctx, new_path, [q for q in ports if q["name"] not in inherited])
    return f"edit part {'.'.join(new_path)}", notes


def op_wire(cfg, A, f, ctx):
    tn = A["top"]["name"]
    a, b = split_path(tn, f.get("a")), split_path(tn, f.get("b"))
    c = next((c for c in A["connects"] if sorted([c[0], c[1]]) == sorted([a, b])), None)
    if c is None:
        raise EditError("no such connection")
    keep = {k: v for k, v in (c[2] or {}).items() if k == "kicad"}  # the import's marker, not shown in the form
    attrs = _attrs(f.get("attrs"))
    notes = _plug(cfg, f, attrs, c[2] or {})
    c[2] = {**attrs, **keep}
    return f"wire {'.'.join(a)} ↔ {'.'.join(b)}", notes


def op_part_attr(cfg, A, f, ctx):
    """One detail of a part (efficiency, fuse…), e.g. from a cell on Power & checks. An empty value removes it."""
    segs = split_path(A["top"]["name"], f.get("path"))
    p = node(A, segs) if segs else None
    if p is None:
        raise EditError("no such part")
    key = re.sub(r"\W+", "_", str(f.get("key") or "").strip())
    if not key or not IDENT.match(key):
        raise EditError("no detail name")
    val = str(f.get("value") or "").strip()
    attrs = p.setdefault("attrs", {})
    old = attrs.get(key, "")
    if old == val:
        raise EditError("No change.")
    if val:
        attrs[key] = val
    else:
        attrs.pop(key, None)
    return f"{segs[-1]}: {key} {old or '-'} -> {val or '-'}", []


def op_port_attr(cfg, A, f, ctx):
    """One detail of one port (voltage, max_current, current…), e.g. from a cell of the Power & checks table.
    An empty value removes the detail. Ports that come from the part's type or .ioc keep it as an override."""
    tn = A["top"]["name"]
    full = split_path(tn, f.get("port"))
    segs, pname = full[:-1], full[-1] if full else ""
    p = node(A, segs) if segs else None
    if p is None:
        raise EditError("no such part")
    key = re.sub(r"\W+", "_", str(f.get("key") or "").strip())
    if not key or not IDENT.match(key):
        raise EditError("no detail name")
    val = str(f.get("value") or "").strip()
    q = next((x for x in p.setdefault("ports", []) if x["name"] == pname), None)
    if q is None:  # a port of the part's type or of its .ioc: store the detail as an override entry
        mp = ((ctx.get("model") or {}).get("parts") or {}).get(".".join([tn] + segs)) or {}
        if not any(x.get("name") == pname for x in mp.get("ports") or []):
            raise EditError(f"{'.'.join(segs)} has no port {pname}")
        q = {"name": pname, "type": "", "conj": False, "attrs": {}}
        p["ports"].append(q)
    attrs = q.setdefault("attrs", {})
    old = attrs.get(key, "")
    if val:
        attrs[key] = val
    else:
        attrs.pop(key, None)
    if not q["type"] and not attrs:
        p["ports"].remove(q)
    if old == val:
        raise EditError("No change.")
    return f"{'.'.join(segs[-1:] + [pname])}: {key} {old or '-'} -> {val or '-'}", []


def op_part_delete(cfg, A, f, ctx):
    segs = split_path(A["top"]["name"], f.get("path"))
    if len(segs) < 2:
        raise EditError("Subsystems are removed in Setup")
    p = node(A, segs)
    if p is None:
        raise EditError("no such part")
    notes = _bridge(A, segs, p)
    gone = drop_refs(A, segs)
    _remove_part(A, segs)
    notes += [f"also removes {g}" for g in gone]
    b = next((x for x in cfg["board"] if board_def(x) == p["type"]), None)
    if b and not _paths_of_type(A, p["type"]):
        cfg["board"].remove(b)
        notes.append(f"also removes board {b['name']} from Setup")
    return f"delete part {'.'.join(segs)}", notes


# ---- fuse boxes and bus bars: you give the number of slots or terminals, the ports and the inner wires are made here.
# A fuse box is a part with fuse_slots = N, an input IN and BAR, what its input feeds. Every fuse in it is a part of its own
# (so its rating, load and BOM line stay), with slot = k and its input wired to BAR.
# A bus bar is a part with terminals = N and ports T1…TN that are all joined; the terminal `feed` is its input.

def _slug(A, parent, title, orig=None):
    """A name for the model file, free in its subsystem."""
    nm = re.sub(r"\W+", "_", str(title or "").strip().lower()).strip("_")
    if not nm:
        raise EditError("Give it a name")
    nm = nm if IDENT.match(nm) and nm not in KEYWORDS else "p_" + nm
    taken = {c["name"] for c in node(A, parent)["parts"]} - {orig}
    k, out = 2, nm
    while out in taken:
        out, k = f"{nm}_{k}", k + 1
    return out


def _count(v, what, hi):
    n = str(v or "").strip()
    if not n.isdigit() or not 1 <= int(n) <= hi:
        raise EditError(f"{what}: give a number from 1 to {hi}")
    return int(n)


def _joined(A, end):
    """[(the other end, the connection)] of a port."""
    return [(c[1] if c[0] == end else c[0], c) for c in A["connects"] if end in (c[0], c[1])]


def _cut(A, c):
    A["connects"] = [x for x in A["connects"] if x is not c]


def _join(A, a, b, attrs=None):
    if a != b and not any(sorted([c[0], c[1]]) == sorted([a, b]) for c in A["connects"]):
        A["connects"].append([a, b, {k: v for k, v in (attrs or {}).items() if k != "kicad"}])


def _power_ends(A, segs, what):
    """A fuse's own (input, output) power port names."""
    p = node(A, segs)
    kinds = {t["name"]: t["kind"] for t in port_types(A)}
    qs = [q for q in (p or {}).get("ports") or [] if kinds.get(q["type"]) == "Power"]
    i, o = [q for q in qs if q["conj"]], [q for q in qs if not q["conj"]]
    if len(i) != 1 or len(o) != 1:
        raise EditError(f"{what} needs exactly one power input and one power output to sit in a fuse box")
    return i[0], o[0]


def _title(p):
    return p["doc"] or p["name"]


def _gen_part(cfg, A, f):
    """The part itself: new, or renamed / moved to another subsystem. -> (path, part, is it new)"""
    tn = A["top"]["name"]
    orig, parent = split_path(tn, f.get("orig")), split_path(tn, f.get("parent"))
    if not parent or len(parent) != 1 or node(A, parent) is None:
        raise EditError("Pick a subsystem")
    title = " ".join(str(f.get("title") or "").split())
    if not orig:
        nm = _slug(A, parent, title)
        p = {"name": nm, "type": None, "doc": title, "ports": [], "parts": [], "attrs": {}}
        node(A, parent)["parts"].append(p)
        new = True
    else:
        p, new = node(A, orig), False
        if p is None:
            raise EditError("no such part")
        if title != _title(p) or parent != orig[:-1]:
            nm = _slug(A, parent, title, orig[-1] if parent == orig[:-1] else None)
            _remove_part(A, orig)
            p["name"] = nm
            node(A, parent)["parts"].append(p)
            if parent + [nm] != orig:
                rename_refs(A, orig, parent + [nm])
        p["doc"] = title
    for k in ("assembly", "part_number", "unit_cost"):
        if k in f:
            v = " ".join(str(f.get(k) or "").split())
            if v:
                p.setdefault("attrs", {})[k] = v
            else:
                p.setdefault("attrs", {}).pop(k, None)
    return parent + [p["name"]], p, new


def _source(A, ctx, full, path):
    """The supply picked in the form: ([part…, port], its type)."""
    if not full:
        return None, None
    far, _, q = _model_port(ctx, full)
    if q.get("kind") != "Power" or q.get("conj"):
        raise EditError(f"{full.split('.', 1)[-1]} is not a power output")
    src = split_path(A["top"]["name"], far) + [q["name"]]
    if src[:-1] == path:
        raise EditError("It cannot feed itself")
    return src, q["type"]


def _power_type(A, default=None):
    """The power type this project uses most."""
    if default:
        return default
    kinds, n = {t["name"]: t["kind"] for t in port_types(A)}, {}

    def walk(p):
        for q in p.get("ports") or []:
            if kinds.get(q["type"]) == "Power":
                n[q["type"]] = n.get(q["type"], 0) + 1
        for c in p["parts"]:
            walk(c)
    walk(A["top"])
    return max(n, key=n.get) if n else "Power"


def _from_stock(attrs, g):
    """A piece taken from the stock: the project has it, and the BOM knows its price."""
    who = " ".join(str(g.get("owner") or "").replace(",", " ").split())
    new = {"bom_got": "1", "bom_borrowed": f"1 {who}" if who else "", "unit_cost": str(g.get("price") or ""), "link": str(g.get("link") or "")}
    attrs.update({k: v for k, v in new.items() if v})


def _box_from(cfg, f, attrs):
    """Which fuse box or bus bar it is: from the stock, or from the extra items of the BOM."""
    if f.get("got") or f.get("bom_item"):
        for k in ("bom_got", "bom_borrowed"):
            attrs.pop(k, None)
    if f.get("got"):
        _from_stock(attrs, f["got"])
    if not f.get("bom_item"):
        return []
    items, i = cfg.get("bom_item") or [], int(f["bom_item"].get("index", -1))
    was = dict(items[i]) if 0 <= i < len(items) else {}
    notes = _from_bom_item(cfg, f["bom_item"], attrs)
    for k, v in was.items():
        if k not in ("item", "qty", "bom_got", "bom_borrowed") and v:
            attrs.setdefault(k, v)
    attrs.setdefault("part_number", was.get("item", ""))
    return notes


def _new_fuse(A, parent, rating, what, typ, asm):
    title = f"Fuse {rating}" + (f", {what}" if what else "")
    nm = _slug(A, parent, title)
    node(A, parent)["parts"].append({"name": nm, "type": None, "doc": title, "parts": [],
                                     "attrs": {"part_number": f"Fuse {rating}", "kind": "safety", "fuse": rating, **({"assembly": asm} if asm else {})},
                                     "ports": [{"name": "IN", "type": typ, "conj": True, "attrs": {}}, {"name": "OUT", "type": typ, "conj": False, "attrs": {}}]})
    return parent + [nm]


def _amps(v):
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*a?\s*$", str(v or ""), re.I)
    return f"{m.group(1).replace(',', '.')} A" if m else None


def op_fuse_box(cfg, A, f, ctx):
    tn, notes = A["top"]["name"], []
    n = _count(f.get("slots"), "Slots", 24)
    path, p, new = _gen_part(cfg, A, f)
    fed, ftype = _source(A, ctx, str(f.get("fed") or ""), split_path(tn, f.get("orig")))
    typ = p["ports"][0]["type"] if p["ports"] else _power_type(A, ftype)
    at = p.setdefault("attrs", {})
    notes += _box_from(cfg, f, at)
    at.setdefault("kind", "safety")
    at["fuse_slots"], at["outputs"] = str(n), "both sides" if str(f.get("outputs") or "") == "both sides" else "one side"
    for nm, conj in (("IN", True), ("BAR", False)):
        if not any(q["name"] == nm for q in p["ports"]):
            p["ports"].append({"name": nm, "type": typ, "conj": conj, "attrs": {}})
    bar, inn = path + ["BAR"], path + ["IN"]
    was = {tuple(e[:-1]): c for e, c in _joined(A, bar)}
    want, used = [], set()
    for r in f.get("fuses") or []:
        k, pick, rating = int(r.get("slot") or 0), str(r.get("fuse") or ""), _amps(r.get("rating"))
        if not pick:
            continue
        if k > n:
            raise EditError(f"Slot {k} has a fuse, but the box now has {n} slot{'s' if n > 1 else ''}. Empty it first.")
        if str(r.get("rating") or "").strip() and not rating:
            raise EditError(f"Slot {k}: write the rating as a number of amps, e.g. 3")
        if pick == "new":
            if not rating:
                raise EditError(f"Slot {k}: give the fuse's rating in amps")
            segs = _new_fuse(A, path[:-1], rating, " ".join(str(r.get("what") or "").split()), typ, at.get("assembly"))
            if r.get("got"):
                _from_stock(node(A, segs)["attrs"], r["got"])
            notes.append(f"adds {_title(node(A, segs))} in slot {k}")
        else:
            segs = split_path(tn, pick)
            if node(A, segs) is None:
                raise EditError(f"no part {pick}")
            if rating:
                node(A, segs).setdefault("attrs", {})["fuse"] = rating
        if tuple(segs) in used:
            raise EditError(f"{_title(node(A, segs))} is in two slots")
        used.add(tuple(segs))
        want.append((k, segs))
    srcs = []  # what feeds the fuses that move in: the box has one input, so they must share it
    for k, segs in want:
        q = node(A, segs)
        qi, _ = _power_ends(A, segs, _title(q))
        if qi["type"] != typ:
            raise EditError(f"{_title(q)} has another port type ({qi['type']}) than the box ({typ})")
        end = segs + [qi["name"]]
        for e, c in _joined(A, end):
            if e == bar:
                continue
            _cut(A, c)
            if e != inn and not (len(e) > 1 and e[-1] == "BAR" and (node(A, e[:-1]) or {}).get("attrs", {}).get("fuse_slots")):
                srcs.append((e, c[2], _title(q)))
        _join(A, bar, end)
        q.setdefault("attrs", {})["slot"] = str(k)
    now = [e for e, _ in _joined(A, inn)]
    src = fed or (now[0] if now else None)
    if not src and srcs:
        src = srcs[0][0]
    odd = [(t, e) for e, _, t in srcs if src and e != src]
    if odd and not fed:
        raise EditError(f"A fuse box has one input for all its fuses, but {odd[0][0]} is fed by {'.'.join(odd[0][1][:-1])} and the rest by "
                        f"{'.'.join(src[:-1])}. Put it in another box, or pick what feeds the box under Fed by.")
    notes += [f"{t} was fed by {'.'.join(e[:-1])}, now by the box" for t, e in odd]
    if src and src not in now:
        for _, c in _joined(A, inn):
            _cut(A, c)
        _join(A, src, inn, next((a for e, a, _ in srcs if e == src), None))
        notes.append(f"{'.'.join(src[:-1])} feeds the box")
    for segs, c in was.items():  # taken out of its slot: it stays on the diagram, fed by what feeds the box
        if segs in used:
            continue
        _cut(A, c)
        q = node(A, list(segs))
        if q is not None:
            q.get("attrs", {}).pop("slot", None)
            if src:
                _join(A, src, c[1] if c[0] == bar else c[0])
            notes.append(f"{_title(q)} is out of the box")
    return f"{'add' if new else 'edit'} fuse box {'.'.join(path)} ({n} slots)", notes


def op_bus_bar(cfg, A, f, ctx):
    tn, notes = A["top"]["name"], []
    n, feed = _count(f.get("terminals"), "Terminals", 40), _count(f.get("feed") or "1", "Fed at terminal", 40)
    if feed > n:
        raise EditError(f"It has {n} terminals, so it cannot be fed at terminal {feed}")
    path, p, new = _gen_part(cfg, A, f)
    opath = split_path(tn, f.get("orig"))
    fed, ftype = _source(A, ctx, str(f.get("fed") or ""), opath)
    typ = p["ports"][0]["type"] if p["ports"] else _power_type(A, ftype)
    at, T = p.setdefault("attrs", {}), lambda k: path + [f"T{k}"]
    old = int(at.get("feed") or 0)
    notes += _box_from(cfg, f, at)
    at.setdefault("kind", "connector")
    for k in range(n + 1, int(at.get("terminals") or 0) + 1):
        if _joined(A, T(k)):
            raise EditError(f"Terminal {k} is wired to {'.'.join(_joined(A, T(k))[0][0][:-1])}. Remove that wire first, then make the bar shorter.")
    if old and old != feed:
        if _joined(A, T(feed)):
            raise EditError(f"Terminal {feed} already feeds {'.'.join(_joined(A, T(feed))[0][0][:-1])}. Pick a free terminal for the input.")
        for c in A["connects"]:
            for i in (0, 1):
                if c[i] == T(old):
                    c[i] = T(feed)
    have = {q["name"]: q for q in p["ports"]}
    p["ports"] = [{**have.get(f"T{k}", {"name": f"T{k}", "type": typ, "attrs": {}}), "conj": k == feed} for k in range(1, n + 1)]
    at["terminals"], at["feed"] = str(n), str(feed)
    if fed and fed not in [e for e, _ in _joined(A, T(feed))]:
        for _, c in _joined(A, T(feed)):
            _cut(A, c)
        _join(A, fed, T(feed))
        notes.append(f"{'.'.join(fed[:-1])} feeds terminal {feed}")
    for r in f.get("outs") or []:
        k, to = int(r.get("t") or 0), str(r.get("to") or "")
        if not to or k == feed:
            continue
        if k > n:
            raise EditError(f"There is no terminal {k} any more")
        far, _, q = _model_port(ctx, to)
        if q.get("kind") != "Power" or not q.get("conj"):
            raise EditError(f"{to.split('.', 1)[-1]} is not a power input")
        if not dm.fits(q["type"], typ):
            raise EditError(f"{to.split('.', 1)[-1]} is {q['type']}, but the bar is {typ}")
        end = split_path(tn, far) + [q["name"]]
        if end[:-1] == opath:
            raise EditError("A bus bar cannot feed itself")
        attrs = None
        for e, c in _joined(A, end):  # an input has one supply: it moves to the bar
            if e != T(k):
                _cut(A, c)
                attrs = attrs or c[2]
                notes.append(f"{'.'.join(end[:-1])} was fed by {'.'.join(e[:-1])}, now by terminal {k}")
        _join(A, T(k), end, attrs)
    return f"{'add' if new else 'edit'} bus bar {'.'.join(path)} ({n} terminals)", notes


def _bridge(A, segs, p):
    """A fuse box or bus bar goes: what it fed is fed by its own supply again."""
    at, out = p.get("attrs") or {}, []
    if at.get("fuse_slots"):
        inn, outs = segs + ["IN"], [segs + ["BAR"]]
    elif at.get("terminals") and at.get("feed"):
        inn, outs = segs + [f"T{at['feed']}"], [segs + [q["name"]] for q in p["ports"] if q["name"] != f"T{at['feed']}"]
    else:
        return out
    src = next((e for e, _ in _joined(A, inn)), None)
    for o in outs:
        for e, c in _joined(A, o):
            (node(A, e[:-1]) or {}).get("attrs", {}).pop("slot", None)
            _cut(A, c)
            if src:
                _join(A, src, e, c[2])
                out.append(f"{'.'.join(e[:-1])} is wired to {'.'.join(src[:-1])}")
    return out


def _model_port(ctx, full):
    m = ctx["model"]
    part, _, port = str(full or "").rpartition(".")
    p = (m or {}).get("parts", {}).get(part)
    q_ = next((x for x in (p or {}).get("ports", []) if x["name"] == port and not x.get("missing")), None)
    if q_ is None:
        raise EditError(f"no port {full}")
    return part, p, q_


def _own_port(A, segs, name):
    p = node(A, segs)
    return next((x for x in p["ports"] if x["name"] == name), None) if p and not p["type"] else None


def op_connect(cfg, A, f, ctx):
    tn = A["top"]["name"]
    a_part, _, qa = _model_port(ctx, f.get("a"))
    a = split_path(tn, a_part) + [qa["name"]]
    b_part = str(f.get("b_part") or "")
    bsegs = split_path(tn, b_part)
    if len(bsegs) < 2 or node(A, bsegs) is None:
        raise EditError("Pick the part at the other end")
    notes = []
    if str(f.get("b_port") or "") == "+new":
        bn = node(A, bsegs)
        if bn["type"]:
            src = "its .ioc file" if any(board_def(x) == bn["type"] for x in cfg["board"]) else f"its type {bn['type']} in the arch file"
            raise EditError(f"{'.'.join(bsegs)} gets its ports from {src}. Pick one of them.")
        nm = check_name(f.get("b_new"), "New port name")
        if any(x["name"] == nm for x in bn["ports"]):
            raise EditError(f"{'.'.join(bsegs)} already has a port {nm}")
        typ = dm.MATES.get(qa["type"], qa["type"])  # an analog input gets an output at the other end
        bn["ports"].append({"name": nm, "type": typ, "conj": not qa["conj"]})
        b = bsegs + [nm]
        notes.append(f"adds port {nm} ({typ}) to {'.'.join(bsegs)}")
    else:
        _, _, qb = _model_port(ctx, f"{b_part}.{f.get('b_port')}")
        if not dm.fits(qa["type"], qb["type"]):
            raise EditError(f"the ends do not match: {qa['name']} is {qa['type']}, {qb['name']} is {qb['type']}")
        b = bsegs + [qb["name"]]
        if qa["conj"] == qb["conj"]:  # one end must be the mirror (~) of the other: flip a port you wrote
            ends = [(b[:-1], b[-1]), (a[:-1], a[-1])]
            if qa["type"] == "AnalogIn" and qb["type"] == "AnalogOut":  # the input is the receiving end
                ends.reverse()
            for segs, nm in ends:
                own = _own_port(A, segs, nm)
                if own:
                    own["conj"] = not own["conj"]
                    break
    if a == b:
        raise EditError("a port cannot connect to itself")
    if any(sorted([c[0], c[1]]) == sorted([a, b]) for c in A["connects"]):
        raise EditError("these two ports are already connected")
    attrs = _attrs(f.get("attrs"))
    notes += _plug(cfg, f, attrs)
    A["connects"].append([a, b, attrs])
    return f"connect {'.'.join(a)} to {'.'.join(b)}", notes


def op_disconnect(cfg, A, f, ctx):
    tn = A["top"]["name"]
    a, b = split_path(tn, f.get("a")), split_path(tn, f.get("b"))
    before = len(A["connects"])
    A["connects"] = [c for c in A["connects"] if sorted([c[0], c[1]]) != sorted([a, b])]
    if len(A["connects"]) == before:
        raise EditError("no such connection")
    return f"disconnect {'.'.join(a)} from {'.'.join(b)}", []


def op_allocate(cfg, A, f, ctx):
    nodes = {n["name"] for n in (ctx["model"] or {}).get("nodes", [])}
    nm = str(f.get("node") or "")
    if nm not in nodes:
        raise EditError(f"no ROS node {nm}")
    launch = str(f.get("launch") or "")
    if launch:  # every node this launch file starts
        if launch not in {l["file"] for l in (ctx["model"] or {}).get("launches", [])}:
            raise EditError(f"no launch file {launch}")
        nm = launch
    to = split_path(A["top"]["name"], f.get("to"))
    A["allocs"] = [x for x in A["allocs"] if x[0][-1] != nm]
    if to:
        if len(to) < 2 or node(A, to) is None:
            raise EditError("Pick the computer or board the node runs on")
        A["allocs"].append([["ROS", nm], to])
        return f"{'launch file' if launch else 'ROS node'} {nm} runs on {'.'.join(to)}", []
    return f"{'launch file' if launch else 'ROS node'} {nm} not allocated", []


def op_satisfy(cfg, A, f, ctx):
    rid = str(f.get("rid") or "").upper()
    if rid not in {r["id"] for r in (ctx["model"] or {}).get("requirements", [])}:
        raise EditError(f"no requirement {rid}")
    tn = A["top"]["name"]
    A["sats"] = [x for x in A["sats"] if x[0] != rid]
    for full in f.get("parts") or []:
        segs = split_path(tn, full)
        if len(segs) < 2 or node(A, segs) is None:
            raise EditError(f"no part {full}")
        A["sats"].append([rid, segs])
    return f"{rid} belongs to {', '.join(f.get('parts') or []) or 'its subsystem'}", []


def op_bom_columns(cfg, A, f, ctx):
    cols = []
    for c in f.get("columns") or []:
        k = re.sub(r"\W+", "_", str(c).strip().lower()).strip("_")
        if k and k not in cols:
            cols.append(k)
    cfg.setdefault("bom", {})["columns"] = cols
    return "BOM columns", []


def op_bom_currency(cfg, A, f, ctx):
    bc = cfg.setdefault("bom", {})
    cur = str(f.get("currency") or "MYR").upper()
    if cur not in ("MYR", "USD", "CNY"):
        raise EditError("currency must be MYR, USD or CNY")
    bc["currency"] = cur
    names = {"MYR": "ringgit", "USD": "US dollars", "CNY": "yuan"}
    return f"BOM: prices without a currency are in {names[cur]}", []


BOM_FIELDS = ("part_number", "manufacturer", "supplier", "link", "unit_cost")


def _plugs(A, name):
    """The details of every wire with this connector."""
    out = [c[2] for c in A["connects"] if c[2] and c[2].get("connector") == name]
    if not out:
        raise EditError("that BOM row no longer exists; reload")
    return out


def op_bom_edit(cfg, A, f, ctx):
    """Edits from the BOM table: details of parts (every part of a row) and extra items."""
    tn = A["top"]["name"]
    extra_cols = list(cfg.get("bom", {}).get("columns", []))
    allowed = set(BOM_FIELDS) | set(extra_cols)
    changed = 0
    for ch in f.get("changes") or []:
        field, val = str(ch.get("field") or ""), str(ch.get("value") or "").strip()
        if field == "got":  # how many of a row are already bought and on the project; kept on its first part
            if not re.fullmatch(r"\d+", val or "x"):
                raise EditError("How many you have must be a whole number")
            if ch.get("index") not in (None, ""):
                items = cfg.setdefault("bom_item", [])
                if not 0 <= int(ch["index"]) < len(items):
                    raise EditError("that BOM item no longer exists; reload")
                holders = [items[int(ch["index"])]]
            elif ch.get("connector"):
                holders = _plugs(A, ch["connector"])
            else:
                ps = [node(A, split_path(tn, full)) for full in ch.get("parts") or []]
                if not ps or any(p is None for p in ps):
                    raise EditError("that BOM row no longer exists; reload")
                holders = [p.setdefault("attrs", {}) for p in ps]
            for at in holders:
                at.pop("bom_got", None)
                at.pop("bom_borrowed", None)
            if int(val):
                holders[0]["bom_got"] = str(int(val))
                who = ", ".join(f"{int(n)} {' '.join(str(k).replace(',', ' ').split())}" for k, n in (ch.get("borrowed") or {}).items() if int(n))
                if who:  # of those, how many are not yours
                    holders[0]["bom_borrowed"] = who
            changed += 1
            continue
        if ch.get("index") not in (None, ""):
            items = cfg.setdefault("bom_item", [])
            i = int(ch["index"])
            if not 0 <= i < len(items):
                raise EditError("that BOM item no longer exists; reload")
            if field == "item":
                if not val:
                    raise EditError("An extra item needs a name")
                items[i]["item"] = val
            elif field == "qty":
                if not re.fullmatch(r"\d+(\.\d+)?", val or "x"):
                    raise EditError(f"Qty must be a number ({items[i]['item']})")
                items[i]["qty"] = val
            elif field in allowed:
                if val:
                    items[i][field] = val
                else:
                    items[i].pop(field, None)
            else:
                raise EditError(f"{field} cannot be edited here")
            changed += 1
            continue
        if ch.get("connector"):  # its price and supplier are kept on the wires that have it
            if field not in allowed or field == "part_number":
                raise EditError(f"{field} of a connector follows from its wires")
            for at in _plugs(A, ch["connector"]):
                at.pop(f"bom_{field}", None)
                if val:
                    at[f"bom_{field}"] = val
            changed += 1
            continue
        if field == "qty":  # a part row: copies bought on top of those in the model (spares, a ground station's radio)
            ps = [node(A, split_path(tn, full)) for full in ch.get("parts") or []]
            if not ps or any(p is None for p in ps):
                raise EditError("that BOM row no longer exists; reload")
            if not re.fullmatch(r"\d+", val or "x"):
                raise EditError("Qty must be a whole number")
            def own(p):
                q = (p.get("attrs") or {}).get("quantity")
                return int(float(q)) if q and re.fullmatch(r"\d+(\.\d+)?", str(q).strip()) else 1
            inmodel = sum(own(p) for p in ps)
            if int(val) < inmodel:
                raise EditError(f"{int(val)} is fewer than the {inmodel} in the model: delete a part to buy fewer")
            for p in ps:
                (p.get("attrs") or {}).pop("bom_extra", None)
            if int(val) > inmodel:
                ps[0].setdefault("attrs", {})["bom_extra"] = str(int(val) - inmodel)
            changed += 1
            continue
        if field not in allowed:
            raise EditError(f"{field} cannot be edited in the BOM; edit the part")
        for full in ch.get("parts") or []:
            p = node(A, split_path(tn, full))
            if p is None:
                raise EditError(f"no part {full}")
            attrs = dict(p.get("attrs") or {})
            if val:
                attrs[field] = val
            else:
                attrs.pop(field, None)
            p["attrs"] = attrs
            changed += 1
    if not changed:
        raise EditError("No change")
    return f"edit BOM ({changed} value{'s' if changed != 1 else ''})", []


def op_bom_item(cfg, A, f, ctx):
    items = cfg.setdefault("bom_item", [])
    idx = f.get("index")
    if f.get("delete"):
        del items[int(idx)]
        return "remove BOM item", []
    item = str(f.get("item") or "").strip()
    if not item:
        raise EditError("Item is required (e.g. M3x8 screw, heat-shrink, zip ties)")
    row = {"item": item, "qty": str(f.get("qty") or "1").strip(), **_attrs(f.get("attrs"))}
    if idx not in (None, ""):
        row.update({k: v for k, v in items[int(idx)].items() if k in ("bom_got", "bom_borrowed")})
        items[int(idx)] = row
        return f"edit BOM item {item}", []
    items.append(row)
    return f"add BOM item {item}", []


PAGES_WORKFLOW = """# Publishes the SysKeel page (read-only) to GitHub Pages on every push.
# Written by SysKeel (Setup > Publish). Enable once: repo Settings > Pages > Source: GitHub Actions.
name: SysKeel page
on:
  push:
    branches: [main, master]
  workflow_dispatch:
permissions:
  contents: read
  pages: write
  id-token: write
  issues: read
concurrency:
  group: pages
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Build the page (it is published even when the model has problems; they show on it)
        run: python3 tools/syskeel/keel.py model --no-open || true
        env:
          GH_TOKEN: ${{ github.token }}
      - run: |
          mkdir -p _site
          cp docs/system.html _site/index.html
          if [ -d docs/media ]; then cp -r docs/media _site/media; fi
      - uses: actions/upload-pages-artifact@v3
        with:
          path: _site
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
"""


def op_pages(cfg, A, f, ctx):
    path = os.path.join(ctx["root"], ".github", "workflows", "syskeel-pages.yml")
    if f.get("disable"):
        if not os.path.exists(path):
            raise EditError("publishing is not set up")
        ctx["extra"].append((path, None))
        return "stop publishing the page to GitHub Pages", []
    ctx["extra"].append((path, PAGES_WORKFLOW))
    return "publish the page to GitHub Pages", ["Then, once: repo Settings > Pages > Source: GitHub Actions."]


# ---------------------------------------------------------------- ROS plan (Software view)

def _act(A, name, create=True):
    a = next((x for x in A.setdefault("acts", []) if x["name"] == name), None)
    if a is None and create:
        a = {"name": name, "doc": "", "out": [], "in": []}
        A["acts"].append(a)
    return a


def _topic(t):
    t = str(t or "").strip()
    if not t:
        raise EditError("Topic is required, e.g. /cmd_vel")
    if not re.match(r"^~?/?[A-Za-z_][\w/{}~]*$", t):
        raise EditError(f"{t} is not a ROS topic name (letters, digits, _ and /)")
    return t if t.startswith(("/", "~")) else "/" + t


def op_ros_node(cfg, A, f, ctx):
    """Plan a node: name, what it does, topics out and in, and where it runs."""
    name = check_name(f.get("name"), "Node")
    orig = str(f.get("orig") or "")
    code = {n["name"] for n in (ctx["model"] or {}).get("nodes", []) if n.get("lang") != "plan"}
    if orig and orig != name:
        if orig in code:
            raise EditError(f"{orig} is in the code; rename it there")
        a = _act(A, orig, False)
        if a:
            a["name"] = name
        for x in A["allocs"]:
            if x[0][-1] == orig:
                x[0][-1] = name
    elif not orig and (_act(A, name, False) or name in code):
        raise EditError(f"there is already a node {name}; click it to edit its plan")
    a = _act(A, name)
    a["doc"] = str(f.get("doc") or "").strip()
    for io in ("out", "in"):
        rows = []
        for r in f.get(io) or []:
            if str(r.get("topic") or "").strip():
                rows.append({"topic": _topic(r["topic"]), "type": str(r.get("type") or "").strip()})
        a[io] = rows
    if "to" in f and [x[1] for x in A["allocs"] if x[0][-1] == name] != ([split_path(A["top"]["name"], f.get("to"))] if f.get("to") else []):
        to = split_path(A["top"]["name"], f.get("to"))
        A["allocs"] = [x for x in A["allocs"] if x[0][-1] != name]
        if to:
            if node(A, to) is None:
                raise EditError(f"no part {'.'.join(to)}")
            A["allocs"].append([["ROS", name], to])
    return f"ROS plan: node {name}", []


def op_ros_node_delete(cfg, A, f, ctx):
    name = str(f.get("name") or "")
    if not _act(A, name, False):
        raise EditError(f"{name} has no plan")
    A["acts"] = [x for x in A["acts"] if x["name"] != name]
    code = {n["name"] for n in (ctx["model"] or {}).get("nodes", []) if n.get("lang") != "plan"}
    if name not in code:
        A["allocs"] = [x for x in A["allocs"] if x[0][-1] != name]
    return f"ROS plan: remove node {name}", []


def op_ros_topic(cfg, A, f, ctx):
    """A topic between nodes: from publishes it, to subscribes to it (either may be empty)."""
    t = _topic(f.get("topic"))
    typ = str(f.get("type") or "").strip()
    nodes = {n["name"]: n for n in (ctx["model"] or {}).get("nodes", [])}
    have = [x for x in next((tp["types"] for tp in (ctx["model"] or {}).get("topics", []) if tp["topic"] == t), []) if x != "?"]
    if have and typ and typ not in have:
        raise EditError(f"{t} carries {have[0]}, not {typ}: both ends of a topic must use the same message type "
                        f"(use another topic name for {typ.split('/')[-1]})")
    typ = typ or (have[0] if have else "")
    if f.get("from") and f.get("from") == f.get("to"):
        raise EditError("A node cannot be both ends of the same new topic; pick two different nodes")
    done = []
    for who, io in ((f.get("from"), "out"), (f.get("to"), "in")):
        if not who:
            continue
        if who not in nodes and not _act(A, who, False):
            raise EditError(f"no ROS node {who}")
        a = _act(A, who)
        n = nodes.get(who)
        if n and n.get("lang") != "plan" and not a["out"] and not a["in"]:  # first plan for a node in code: start from what the code does
            a["out"] = [{"topic": e["topic"], "type": e["type"]} for e in n["pub"] if not e.get("planned")]
            a["in"] = [{"topic": e["topic"], "type": e["type"]} for e in n["sub"] if not e.get("planned")]
        if not any(x["topic"] == t for x in a[io]):
            a[io].append({"topic": t, "type": typ})
        done.append(f"{who} {'publishes' if io == 'out' else 'subscribes to'} {t}")
    if not done:
        if any(x["topic"] == t for x in A.setdefault("items", [])) or have or t in {tp["topic"] for tp in (ctx["model"] or {}).get("topics", [])}:
            raise EditError(f"{t} already exists; connect it from its ● handle")
        A["items"].append({"topic": t, "type": typ})
        return f"ROS plan: topic {t}", []
    return "ROS plan: " + ", ".join(done), []


def _code_uses(ctx, t):
    return [f"{n['name']}" for n in (ctx["model"] or {}).get("nodes", []) for r in ("pub", "sub") for x in n[r] if x["topic"] == t and not x.get("planned")]


def op_ros_topic_edit(cfg, A, f, ctx):
    orig, t = str(f.get("orig") or ""), _topic(f.get("topic"))
    typ = str(f.get("type") or "").strip()
    if t != orig and _code_uses(ctx, orig):
        raise EditError(f"{orig} is used in the code ({', '.join(_code_uses(ctx, orig))}): rename it there")
    hit = False
    for a in A.get("acts", []):
        for io in ("out", "in"):
            for x in a[io]:
                if x["topic"] == orig:
                    x["topic"], x["type"], hit = t, typ or x["type"], True
    for x in A.get("items", []):
        if x["topic"] == orig:
            x["topic"], x["type"], hit = t, typ or x["type"], True
    if not hit:
        raise EditError(f"{orig} is not planned")
    return f"ROS plan: topic {orig}" + (f" → {t}" if t != orig else "") + (f" ({typ})" if typ else ""), []


def op_ros_topic_delete(cfg, A, f, ctx):
    t = str(f.get("topic") or "")
    if _code_uses(ctx, t):
        raise EditError(f"{t} is used in the code ({', '.join(_code_uses(ctx, t))}): remove it there")
    for a in A.get("acts", []):
        for io in ("out", "in"):
            a[io] = [x for x in a[io] if x["topic"] != t]
    A["items"] = [x for x in A.get("items", []) if x["topic"] != t]
    return f"ROS plan: remove topic {t}", []


def op_ros_unplan(cfg, A, f, ctx):
    """Drop one planned topic from a node."""
    a = _act(A, str(f.get("node") or ""), False)
    if not a:
        raise EditError("that node has no plan")
    t = str(f.get("topic") or "")
    for io in ([f["io"]] if f.get("io") in ("out", "in") else ["out", "in"]):
        a[io] = [x for x in a[io] if x["topic"] != t]
    return f"ROS plan: {a['name']} without {t}", []


def op_ros_link(cfg, A, f, ctx):
    """Mark the wire that carries ROS (micro-ROS agent link, Ethernet...) between two computers."""
    tn = A["top"]["name"]
    ends = [split_path(tn, f.get("a")), split_path(tn, f.get("b"))]
    via = str(f.get("via") or "").strip()
    for c in A["connects"]:
        if sorted([c[0], c[1]]) == sorted(ends):
            if via:
                c[2]["ros"] = via
            else:
                c[2].pop("ros", None)
            return (f"ROS link {'.'.join(ends[0])} ↔ {'.'.join(ends[1])}: {via}" if via
                    else f"ROS link removed from {'.'.join(ends[0])} ↔ {'.'.join(ends[1])}"), []
    raise EditError("no such wire; connect the two in the Electrical view first")


def op_layout(cfg, A, f, ctx):
    """Where blocks were moved by hand, per view; committed so the whole team sees the same arrangement."""
    path = os.path.join(ctx["root"], "docs", "model", "layout.json")
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    v = str(f.get("view") or "")
    if not v:
        raise EditError("which view?")
    pos = {str(k): {"x": round(float(p.get("x", 0)), 1), "y": round(float(p.get("y", 0)), 1)} for k, p in (f.get("pos") or {}).items()
           if isinstance(p, dict) and (abs(float(p.get("x", 0))) > .5 or abs(float(p.get("y", 0))) > .5)}
    if pos:
        data[v] = pos
    else:
        data.pop(v, None)
    ctx["extra"].append((path, json.dumps(data, indent=1, sort_keys=True) + "\n"))
    return f"layout: {v.split(':')[0]}" + ("" if pos else " (automatic again)"), []



def op_kicad_import(cfg, A, f, ctx):
    """Parts, ports and wires from a KiCad netlist. Imported ports and wires carry 'kicad' so a re-import replaces them."""
    import dockicad as K
    try:
        comps, nets = K.read(ctx["root"], str(f.get("file") or ""))
    except K.KicadError as ex:
        raise EditError(str(ex))
    tn, mparts, notes = A["top"]["name"], (ctx["model"] or {}).get("parts", {}), []
    info = {c["ref"]: c for c in comps}
    sel = {c["ref"]: c for c in f.get("comps") or [] if c.get("include") and c.get("ref") in info}
    if not sel:
        raise EditError("Pick at least one component to import")
    A["port_defs"].setdefault("Net", {"super": "Signal", "doc": "Signal net from the KiCad schematic"})
    A["port_defs"].setdefault("PowerRail", {"super": "Power", "doc": "Power rail"})
    for k, old, new in (("Net", "a signal net from the KiCad schematic", "Signal net from the KiCad schematic"), ("PowerRail", "a power rail", "Power rail")):
        if A["port_defs"][k].get("doc") == old:  # wording of earlier imports
            A["port_defs"][k]["doc"] = new
    path = {}

    # where each component goes. Renames are applied together, so names can be swapped or passed on (U6 takes U7's old name).
    plan = {}
    for ref, c in sel.items():
        sub = str(c.get("subsystem") or "")
        if node(A, [sub]) is None:
            raise EditError(f"{ref}: pick a subsystem for it")
        name = check_name(c.get("name") or ref.lower(), f"{ref} name")
        was = split_path(tn, c["target"]) if c.get("target") else None
        was = was if was and node(A, was) is not None else None
        plan[ref] = (was, was if was and was[0] == sub and was[-1] == name else [sub, name])
    seen = {}
    for ref, (was, segs) in plan.items():
        if tuple(segs) in seen:
            raise EditError(f"{seen[tuple(segs)]} and {ref} both go to {'.'.join(segs)}: give one another name")
        seen[tuple(segs)] = ref
    moving = {ref: ws for ref, ws in plan.items() if ws[0] and ws[1] != ws[0]}
    held = {}
    for n, (ref, (was, segs)) in enumerate(moving.items()):  # lift the moving parts out first, links parked on a temporary name
        tmp = [was[0], f"__kicad_move_{n}"]
        held[ref] = (node(A, was), tmp)
        _remove_part(A, was)
        rename_refs(A, was, tmp)
    for ref, (was, segs) in moving.items():
        p, tmp = held[ref]
        if node(A, segs) is None:  # renamed or moved: the part goes with it, links follow
            p["name"] = segs[-1]
            node(A, [segs[0]])["parts"].append(p)
            rename_refs(A, tmp, segs)
        else:  # onto a part that stays: that one becomes this component; the old one goes back, without the reference
            back = was if node(A, was) is None else [was[0], f"{was[-1]}_old"]
            (p.setdefault("attrs", {})).pop("kicad_ref", None)
            p["name"] = back[-1]
            node(A, [back[0]])["parts"].append(p)
            rename_refs(A, tmp, back)
    for ref, (was, segs) in plan.items():
        c = sel[ref]
        if node(A, segs) is None:
            k = info[ref]
            node(A, [segs[0]])["parts"].append({"name": segs[1], "type": None, "doc": k["value"] or k["part"],  # the component's value; the library symbol's name is no description
                                                "ports": [], "parts": [], "attrs": {}})
        p = node(A, segs)
        k = info[ref]
        old_ref = (p.get("attrs") or {}).get("kicad_ref")
        if old_ref and old_ref != ref and not (mparts.get(f"{tn}.{'.'.join(segs)}") or {}).get("board"):
            # this part was another component before: its description and buying details were that one's, not this one's
            p["doc"] = k["value"] or k["part"]
            for fk in BOM_FIELDS + ("footprint",):
                (p.get("attrs") or {}).pop(fk, None)
        p["attrs"] = {**(p.get("attrs") or {}), "kicad_ref": ref}
        if not (mparts.get(f"{tn}.{'.'.join(segs)}") or {}).get("board"):
            p["attrs"].setdefault("part_number", k["value"])
            if k["footprint"]:
                p["attrs"].setdefault("footprint", k["footprint"].split(":")[-1])
            if c.get("kind"):
                p["attrs"]["kind"] = c["kind"]
        path[ref] = segs
    mp = lambda segs: mparts.get(f"{tn}.{'.'.join(segs)}") or {}
    is_board = lambda segs: bool(mp(segs).get("board"))
    pinmap = {}
    for ref, segs in path.items():
        if is_board(segs):
            pinmap[ref] = {str(pn[0]).upper(): (q["name"], q["type"]) for q in mp(segs).get("ports", []) for pn in (q.get("pins") or []) if pn}
    # a re-import replaces what the last one made; details you added to imported ports are kept
    old = {}
    A["connects"] = [c for c in A["connects"] if not (c[2] or {}).get("kicad")]
    for segs in path.values():
        p = node(A, segs)
        for q in p["ports"]:
            if (q.get("attrs") or {}).get("kicad"):
                old[(tuple(segs), q["name"])] = {a: v for a, v in q["attrs"].items() if a != "kicad"}
        p["ports"] = [q for q in p["ports"] if not (q.get("attrs") or {}).get("kicad")]

    def port(segs, name, typ, conj, attrs):
        p = node(A, segs)
        if not any(q["name"] == name for q in p["ports"]):
            p["ports"].append({"name": name, "type": typ, "conj": conj, "attrs": {**attrs, **old.get((tuple(segs), name), {}), "kicad": "1"}})
        return segs + [name]

    def connect(a, b, net):
        if a == b:
            return
        c = next((c for c in A["connects"] if sorted([c[0], c[1]]) == sorted([a, b])), None)
        if c:
            c[2]["kicad"] = ", ".join(sorted(set(c[2]["kicad"].split(", ")) | {net}))
        else:
            A["connects"].append([a, b, {"kicad": net}])
    # parts an earlier import brought in that are now unticked, or gone from the schematic
    def walk(p, segs):
        for ch in p["parts"]:
            yield segs + [ch["name"]], ch
            yield from walk(ch, segs + [ch["name"]])
    removed = []
    for segs, p in list(walk(A["top"], [])):
        if not (p.get("attrs") or {}).get("kicad_ref") or segs in path.values():
            continue
        p["ports"] = [q for q in p["ports"] if not (q.get("attrs") or {}).get("kicad")]
        hand = set(p["attrs"]) - {"kicad_ref", "part_number", "footprint", "kind"}
        if not (mparts.get(f"{tn}.{'.'.join(segs)}") or {}).get("board") and not p["ports"] and not p["parts"] and not p.get("type") and not hand:
            drop_refs(A, segs)
            _remove_part(A, segs)
            removed.append(segs[-1])
        else:  # a board, or something you added to by hand: it stays, without what the import made
            p["attrs"].pop("kicad_ref", None)
    if removed:
        notes.append(f"Removed {len(removed)} part(s) left out of this import: {', '.join(removed[:8])}{'…' if len(removed) > 8 else ''}")
    # which end of a power rail feeds it: a power_out pin, a battery, or a converter's output (its other rail is its input)
    kind_of = {r: (sel[r].get("kind") or (node(A, path[r]).get("attrs") or {}).get("kind") or "") for r in path}
    boards_ = {r for r in path if is_board(path[r])}
    motor = K.motor_nets(nets, {r: kind_of.get(r, "") for r in path}, boards_)  # M1A, M1A_S…: motor current, so power
    is_pw = lambda n: K.is_power(n["name"]) or n["name"] in motor
    rails = {}
    for n in nets:
        if is_pw(n) and not K.is_ground(n["name"]):
            for x in n["nodes"]:
                rails.setdefault(x["ref"], set()).add(n["name"])
    rank = lambda nm: 1000 if K.SUPPLY_IN.search(K.short_net(nm)) else float((K.voltage(nm) or "0").split()[0])
    conv_in = {r: max(rs, key=rank) for r, rs in rails.items() if kind_of.get(r) == "power_conversion" and len(rs) > 1}

    def feeds0(r, n):
        # a board draws from a rail (its own regulator pin is ignored: the rail is what you wire it to)
        return (not is_board(path[r]) and any(x["ref"] == r and x["type"] == "power_out" for x in n["nodes"])) or kind_of.get(r) == "power_source" or \
            (kind_of.get(r) == "power_conversion" and conv_in.get(r) != n["name"])
    byname = {n["name"]: n for n in nets}
    # a part on two rails that is not a converter (a jumper, a switch, an e-stop) passes power through:
    # the rail something else feeds is its input, the other one its output
    through = {}
    for r, rs in rails.items():
        if r in path and len(rs) == 2 and kind_of.get(r) not in ("power_source", "power_conversion"):
            fed = [nm for nm in rs if any(feeds0(x["ref"], byname[nm]) for x in byname[nm]["nodes"] if x["ref"] != r and x["ref"] in path)]
            if len(fed) == 1:
                through[r] = fed[0]

    flow_hub, flow_dist = K.power_flow(nets, {r: kind_of.get(r, "") for r in path}, boards_, motor)

    def feeds(r, n):
        if flow_dist.get(n["name"]) == r:  # a rail / bus bar hands the rail on to everything on it
            return True
        if n["name"] in flow_hub:  # walked from the battery: the part that feeds this rail
            return flow_hub[n["name"]] == r
        return feeds0(r, n) or (r in through and through[r] != n["name"])
    gnd, skipped = bool(f.get("gnd")), []
    cfg["kicad"] = {"file": str(f.get("file") or ""), "skip": sorted(r for r in info if r not in sel), "gnd": gnd}
    for n in nets:
        nodes = [x for x in n["nodes"] if x["ref"] in path]
        refs = list(dict.fromkeys(x["ref"] for x in nodes))
        if len(refs) < 2:
            continue
        nm = K.short_net(n["name"])
        if is_pw(n):
            if K.is_ground(n["name"]) and not gnd:
                continue
            v = K.voltage(n["name"])
            ends = {r: port(path[r], K.ident(K.power_port(nm)), "PowerRail", not feeds(r, n), {"voltage": v} if v else {}) for r in refs}
            src = flow_hub.get(n["name"]) if flow_hub.get(n["name"]) in ends else None
            if not src:
                src = sorted(refs, key=lambda r: ends[r][-1] in [q["name"] for q in node(A, ends[r][:-1])["ports"] if q.get("conj")])[0]  # wire from a source
            d = flow_dist.get(n["name"]) if flow_dist.get(n["name"]) in ends else None
            if d:  # through the rail / bus bar: source -> it -> everything else
                connect(ends[src], ends[d], nm)
            for r in refs:
                if r not in (src, d):
                    connect(ends[d or src], ends[r], nm)
            continue
        anchor = None
        for x in nodes:
            if x["ref"] in pinmap:
                hit = next((pinmap[x["ref"]][t.upper()] for t in re.split(r"[/\s,]+", x["fn"] or "") if t.upper() in pinmap[x["ref"]]), None)
                if hit:
                    anchor = (x["ref"], path[x["ref"]] + [hit[0]], hit[1])
                else:
                    skipped.append(f"{x['ref']}.{x['fn'] or x['pin']}")
                break
        if anchor:
            for r in refs:
                if r != anchor[0] and not is_board(path[r]):
                    pr = path[r]  # already wired by hand to this board port: keep that wire, make no second one
                    if any((c[0] == anchor[1] and c[1][:-1] == pr) or (c[1] == anchor[1] and c[0][:-1] == pr) for c in A["connects"] if not (c[2] or {}).get("kicad")):
                        continue
                    connect(anchor[1], port(pr, K.ident(anchor[1][-1].lower()), anchor[2], True, {}), nm)
            continue
        if any(x["ref"] in pinmap for x in nodes):
            continue
        ends = []
        for i, r in enumerate(refs):
            x = next(y for y in nodes if y["ref"] == r)
            pname = K.ident(x["fn"] or "pin" + x["pin"]) if nm.startswith(("Net-(", "unconnected")) else K.ident(nm)
            ends.append(port(path[r], pname, "Net", i > 0, {"pin": x["pin"]}))
        for e2 in ends[1:]:
            connect(ends[0], e2, nm)
    if skipped:
        notes.append(f"{len(skipped)} board pin(s) are not set up in the .ioc, so their nets were left out: {', '.join(skipped[:6])}{'…' if len(skipped) > 6 else ''}")
    wires = sum(1 for c in A["connects"] if (c[2] or {}).get("kicad"))
    return f"KiCad import: {len(path)} part(s), {wires} wire(s) from {f.get('file')}", notes


def _kinds(cfg):
    if not cfg.get("kind"):  # the first change makes the standard list the project's own
        cfg["kind"] = [{"key": k, "label": l, "group": g, "color": c} for k, l, g, c in dm.DEFAULT_KINDS]
    return cfg["kind"]


def op_kind(cfg, A, f, ctx):
    ks = _kinds(cfg)
    key = re.sub(r"[^a-z0-9_-]+", "_", str(f.get("key") or "").strip().lower()).strip("_")
    orig = str(f.get("orig") or "")
    if orig == "other":
        key = "other"
    if not key:
        raise EditError("Key is required, e.g. camera")
    label = str(f.get("label") or "").strip() or key
    color = str(f.get("color") or "grey")
    group = str(f.get("group") or "structure")
    words = [w.strip() for w in str(f.get("words") or "").split(",") if w.strip()]
    if group not in dict(dm.KIND_GROUPS):
        raise EditError(f"unknown group {group}")
    cur = next((k for k in ks if k["key"] == orig), None) if orig else None
    if (not cur or key != orig) and any(k["key"] == key for k in ks):
        raise EditError(f"there is already a kind {key}")
    if cur:
        if key != orig:  # parts keep their kind under the new key
            def walk(p):
                if (p.get("attrs") or {}).get("kind") == orig:
                    p["attrs"]["kind"] = key
                for ch in p.get("parts", []):
                    walk(ch)
            walk(A["top"])
        cur.update(key=key, label=label, color=color, group=group)
        if words: cur["words"] = words
        else: cur.pop("words", None)
        return f"part kind {orig}" + (f" → {key}" if key != orig else ""), []
    ks.insert(len(ks) - 1 if ks and ks[-1]["key"] == "other" else len(ks), {"key": key, "label": label, "group": group, "color": color} | ({"words": words} if words else {}))
    return f"part kind {key}", []


def op_kind_delete(cfg, A, f, ctx):
    ks = _kinds(cfg)
    key = str(f.get("key") or "")
    if key == "other":
        raise EditError("“other” is the fallback kind and stays")
    if not any(k["key"] == key for k in ks):
        raise EditError(f"no kind {key}")
    cfg["kind"] = [k for k in ks if k["key"] != key]

    def walk(p):
        if (p.get("attrs") or {}).get("kind") == key:
            p["attrs"].pop("kind")
        for ch in p.get("parts", []):
            walk(ch)
    walk(A["top"])
    return f"remove part kind {key}", []


def op_kinds_standard(cfg, A, f, ctx):
    """Use the systems-engineering list of kinds; parts whose stored kind is not in it are sorted by what they are."""
    cfg["kind"] = [{"key": k, "label": l, "group": g, "color": c} for k, l, g, c in dm.DEFAULT_KINDS]
    keys = {k for k, *_ in dm.DEFAULT_KINDS}
    mparts, tn, moved = (ctx["model"] or {}).get("parts", {}), A["top"]["name"], []

    def walk(p, segs):
        a = p.get("attrs") or {}
        if a.get("kind") and a["kind"] not in keys:
            mp = mparts.get(".".join([tn] + segs)) or {"name": p["name"], "type": p.get("type"), "doc": p.get("doc"), "attrs": a}
            g = dm.guess_kind(mp)
            if a["kind"] == "sensor" and g == "other":
                g = "perception"
            if a["kind"] == "power" and g == "other":
                g = "power_conversion"
            moved.append(f"{'.'.join(segs)}: {a['kind']} → {g}")
            a["kind"] = g
        for ch in p.get("parts", []):
            walk(ch, segs + [ch["name"]])
    walk(A["top"], [])
    return "part kinds: the standard list" + (f" ({len(moved)} part(s) re-sorted)" if moved else ""), moved[:12]


def op_cad_file(cfg, A, f, ctx):
    """Which .glb the 3D view shows."""
    rel_ = str(f.get("file") or "")
    if rel_ not in dm.find_cad(ctx["root"]):
        raise EditError(f"{rel_} is not a .glb in this repo")
    cfg["cad"] = {"file": rel_}
    return f"3D view: {rel_}", []


def op_cad_link(cfg, A, f, ctx):
    """Tie a component of the 3D model to a part (attribute cad = its name in the CAD file), or untie it."""
    segs = split_path(A["top"]["name"], f.get("path"))
    p = node(A, segs) if segs else None
    comp = " ".join(str(f.get("cad") or "").split())
    if not comp:
        raise EditError("no CAD component given")
    def walk(q):
        for ch in q["parts"]:
            yield ch
            yield from walk(ch)
    for q in walk(A["top"]):  # one component belongs to one part
        if (q.get("attrs") or {}).get("cad") == comp:
            q["attrs"].pop("cad")
    if p is None:
        return f"3D: {comp} no longer tied to a part", []
    p.setdefault("attrs", {})["cad"] = comp
    return f"3D: {comp} is {segs[-1]}", []


OPS = {"cad_file": op_cad_file, "cad_link": op_cad_link, "kinds_standard": op_kinds_standard, "kind": op_kind, "kind_delete": op_kind_delete, "kicad_import": op_kicad_import, "layout": op_layout, "ros_topic_edit": op_ros_topic_edit, "ros_topic_delete": op_ros_topic_delete, "ros_node": op_ros_node, "ros_node_delete": op_ros_node_delete, "ros_topic": op_ros_topic, "ros_unplan": op_ros_unplan, "ros_link": op_ros_link,
       "assembly": op_assembly, "assembly_delete": op_assembly_delete,
       "subsystem": op_subsystem, "subsystem_delete": op_subsystem_delete, "subsystem_restore": op_subsystem_restore,
       "subsystem_move": op_subsystem_move, "board": op_board, "board_remove": op_board_remove, "ros_paths": op_ros_paths,
       "port_type": op_port_type, "port_type_delete": op_port_type_delete, "part": op_part, "fuse_box": op_fuse_box, "bus_bar": op_bus_bar, "part_delete": op_part_delete, "port_attr": op_port_attr, "part_attr": op_part_attr,
       "connect": op_connect, "disconnect": op_disconnect, "allocate": op_allocate, "satisfy": op_satisfy,
       "wire": op_wire, "bom_columns": op_bom_columns, "bom_currency": op_bom_currency, "bom_edit": op_bom_edit, "bom_item": op_bom_item, "pages": op_pages}


def _pin_case(A, model):
    """Board pins keep the .ioc's capitals since 0.6.4: rewrite older lower-case references to match."""
    parts = (model or {}).get("parts", {})
    tn = A["top"]["name"]

    def real(segs):
        p = parts.get(".".join([tn] + segs[:-1]))
        if p:
            hit = next((q["name"] for q in p.get("ports", []) if q["name"].lower() == segs[-1].lower() and not q.get("missing")), None)
            if hit:
                segs[-1] = hit
    for c in A["connects"]:
        real(c[0])
        real(c[1])

    def walk(p, prefix):
        mp = parts.get(".".join([tn] + prefix))
        if mp:
            for q in p.get("ports", []):
                hit = next((x["name"] for x in mp.get("ports", []) if x["name"].lower() == q["name"].lower()), None)
                if hit:
                    q["name"] = hit
        for ch in p.get("parts", []):
            walk(ch, prefix + [ch["name"]])
    walk(A["top"], [])


def run(op, root, f, model):
    """Returns (writes, message, notes). Nothing is written here."""
    cfg = load_cfg(root)
    A = load_arch(root, cfg)
    adopt(cfg, A)
    _pin_case(A, model)
    ctx = {"root": root, "model": model, "extra": []}
    msg, notes = OPS[op](cfg, A, f, ctx)
    if A and A.get("renamed"):
        moved = _layout_renamed(root, A["top"]["name"], A["renamed"])
        if moved and not any(os.path.basename(p) == "layout.json" for p, _ in ctx["extra"]):
            ctx["extra"].append(moved)
    ensure_boxes(cfg, A)
    writes = []
    for path, text in [(cfg_path(root), cfg_text(cfg)), (arch_path(root, cfg), arch_text(A, cfg))] + synced_files(root, cfg) + ctx["extra"]:
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        if text != old:
            writes.append((path, text))
    if not writes:
        raise EditError("No change.")
    return writes, msg, notes


# ================================================================ part library (templates shared between projects)
# Folders are listed per computer in ~/.config/syskeel/settings.json, so one library can serve
# every project. A folder inside the project is committed with it (shared with the team);
# a folder outside is only written.

def settings_path():
    new = os.path.join(os.path.expanduser("~"), ".config", "syskeel", "settings.json")
    old = new.replace("syskeel", "doc-kit")
    if not os.path.exists(new) and os.path.exists(old):  # saved before the rename
        os.makedirs(os.path.dirname(new), exist_ok=True); shutil.copy2(old, new)
    return new


def load_settings():
    try:
        with open(settings_path(), encoding="utf-8") as fh:
            s = json.load(fh)
    except (OSError, ValueError):
        s = {}
    s.setdefault("libraries", [])
    s.setdefault("default", None)
    s.setdefault("recent", [])
    return s


def _recent(s, p):
    s["recent"] = [p] + [x for x in s.get("recent", []) if x != p][:9]


def lib_abs(root, p):
    p = os.path.expanduser(str(p or "").strip())
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(root, p))


def _in_repo(root, path):
    return os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)


OWN_PARTS = "docs/model/parts"  # every project has this one, without setting it up


def _libs(root, s):
    """(folders, default): the project's own first, then the ones added on this computer."""
    own = lib_abs(root, OWN_PARTS)
    libs = [OWN_PARTS] + [p for p in s["libraries"] if lib_abs(root, p) != own]
    d = s["default"] if s["default"] in libs and os.path.isdir(lib_abs(root, s["default"])) else OWN_PARTS
    return libs, d


def library_info(root):
    s = load_settings()
    folders = []
    libs, default = _libs(root, s)
    for p in libs:
        full = lib_abs(root, p)
        temps = []
        if os.path.isdir(full):
            for fn in sorted(os.listdir(full)):
                if fn.endswith(".json"):
                    try:
                        t = json.load(open(os.path.join(full, fn), encoding="utf-8"))
                        temps.append({"file": fn, "name": t.get("name", fn[:-5]), "doc": t.get("doc", ""),
                                      "attrs": t.get("attrs", {}), "ports": t.get("ports", [])})
                    except (OSError, ValueError):
                        pass
        folders.append({"path": p, "full": full, "exists": os.path.isdir(full), "own": p == OWN_PARTS, "in_repo": _in_repo(root, full),
                        "default": p == default, "templates": temps})
    return {"folders": folders, "default": default, "settings": settings_path(), "recent": s.get("recent", [])}


def _folder_suggestions(root):
    """Folders you might keep parts in: this project's folders (two levels) and the top of your home folder."""
    out = ["docs/model/parts"]
    skip = {".git", "node_modules", "__pycache__", "build", "install", "log", "tools"}
    for base, depth in ((root, 2), (os.path.expanduser("~"), 1)):
        stack = [(base, 0)]
        while stack:
            cur, lv = stack.pop()
            try:
                names = sorted(os.listdir(cur))
            except OSError:
                continue
            for n in names:
                full = os.path.join(cur, n)
                if n.startswith(".") or n in skip or not os.path.isdir(full):
                    continue
                out.append(os.path.relpath(full, root) if base == root else "~/" + os.path.relpath(full, base))
                if lv + 1 < depth:
                    stack.append((full, lv + 1))
    return list(dict.fromkeys(out))[:200]


def run_library(op, root, f):
    """Returns (writes, message, notes); writes may lie outside the project (then they are not committed)."""
    s = load_settings()
    writes, notes = [], []

    def save_settings():
        for w in [w for w in writes if w[0] == settings_path()]:
            writes.remove(w)
        writes.append((settings_path(), json.dumps(s, indent=2) + "\n"))
    if op == "lib_folder":
        p = str(f.get("path") or "").strip()
        if not p:
            raise EditError("Folder is required, e.g. ~/robotics/parts or docs/model/parts")
        full = lib_abs(root, p)
        if not os.path.isdir(full):
            writes.append((os.path.join(full, ".keep"), ""))
        if p not in s["libraries"] and full != lib_abs(root, OWN_PARTS):
            s["libraries"].append(p)
        _recent(s, p)
        if f.get("default"):
            s["default"] = p
        save_settings()
        notes.append("inside the project: templates there are committed and shared with the team" if _in_repo(root, full)
                     else "outside the project: templates there stay on this computer (share the folder yourself, e.g. a git repo)")
        return writes, f"part library {p}", notes
    if op == "lib_folder_remove":
        p = f.get("path")
        if p not in s["libraries"]:
            raise EditError("no such library folder")
        s["libraries"].remove(p)
        if s["default"] == p:
            s["default"] = None
        save_settings()
        return writes, f"forget part library {p} (its files are kept)", notes
    if op == "lib_default":
        if f.get("path") not in _libs(root, s)[0]:
            raise EditError("no such library folder")
        s["default"] = f["path"]
        save_settings()
        return writes, f"default part library {f['path']}", notes
    if op == "template_save":
        libs, default = _libs(root, s)
        folder = str(f.get("folder") or default).strip()
        if lib_abs(root, folder) == lib_abs(root, OWN_PARTS):
            folder = OWN_PARTS
        if folder not in libs:
            s["libraries"].append(folder)
            notes.append(f"new parts folder {folder}")
        if s.get("recent", [None])[:1] != [folder]:
            _recent(s, folder)
            save_settings()
        name = str(f.get("name") or "").strip()
        if not name:
            raise EditError("Template name is required, e.g. ICM-42688-P")
        fn = re.sub(r"[^\w.-]+", "_", name).strip("_") + ".json"
        full = os.path.join(lib_abs(root, folder), fn)
        ports = []
        for r in f.get("ports") or []:
            if str(r.get("name") or "").strip():
                ports.append({"name": check_name(r["name"], "Port"), "type": str(r.get("type") or ""), "attrs": _attrs(r.get("attrs"))})
        t = {"name": name, "doc": str(f.get("doc") or "").strip(), "attrs": _attrs(f.get("attrs")), "ports": ports}
        orig = f.get("orig_file")
        if orig and orig != fn:
            writes.append((os.path.join(lib_abs(root, f.get("orig_folder") or folder), orig), None))
        elif os.path.exists(full) and not orig:
            raise EditError(f"{fn} already exists in {folder}; edit that template instead")
        writes.append((full, json.dumps(t, indent=2, ensure_ascii=False) + "\n"))
        return writes, f"parts library: {name}", notes
    if op == "template_delete":
        full = os.path.join(lib_abs(root, f.get("folder")), os.path.basename(str(f.get("file") or "")))
        if not os.path.exists(full):
            raise EditError("no such template")
        writes.append((full, None))
        return writes, f"parts library: delete {f.get('file')}", notes
    raise EditError(f"unknown library operation {op}")


LIB_OPS = {"lib_folder", "lib_folder_remove", "lib_default", "template_save", "template_delete"}
