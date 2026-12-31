"""
docstock.py - workshop stock: what you own and where it is.

One list for every project: workshop/stock.toml in a folder above the project (e.g. Projects/workshop next to
Projects/rover), in its own git repo. The page (Stock) reads and edits it; changes are committed there, not pushed.
A count is a number, or "more than" (">10") for a pile nobody counts. Python standard library only (3.11+).
"""
import atexit
import os
import re
import subprocess
import threading

try:
    import tomllib
except ImportError:
    tomllib = None

FIELDS = ("name", "size", "category", "qty", "location", "owner", "low", "part_number", "link", "price", "notes")
HEAD = "# Workshop stock. Edited from the SysKeel page (Stock). Hand edits are fine, but the page rewrites this file in this layout.\n"
_lock = threading.RLock()
_pending, _timer = [], None


class StockError(Exception):
    pass


def _tq(s):
    return '"' + re.sub(r"\s+", " ", str(s)).strip().replace("\\", "\\\\").replace('"', '\\"') + '"'


def parents(root):
    """Folders above the project where a shared stock can live, nearest first (inside the home folder only)."""
    out, d, home = [], os.path.dirname(os.path.realpath(root)), os.path.realpath(os.path.expanduser("~"))
    while len(out) < 4 and d != os.path.dirname(d) and d != home:
        out.append(d)
        d = os.path.dirname(d)
    return out


def find(root):
    return next((p for p in (os.path.join(d, "workshop", "stock.toml") for d in parents(root)) if os.path.isfile(p)), None)


def load(path):
    if tomllib is None:
        raise StockError("Stock needs Python 3.11 or newer")
    try:
        with open(path, "rb") as fh:
            d = tomllib.load(fh)
    except tomllib.TOMLDecodeError as e:
        raise StockError(f"workshop/stock.toml: {e}")
    items = [{k: str(i.get(k, "")) for k in FIELDS} for i in d.get("item", []) if i.get("name")]
    items = [{**i, "location": str(x.get("where", "")), "qty": str(x.get("qty", "0"))} for i, raw in zip(items, [i for i in d.get("item", []) if i.get("name")])
             for x in (raw.get("places") or [{"where": i["location"], "qty": i["qty"]}])]  # several places: one pile for each
    for i in items:  # "With me" is no label at all
        i["location"] = "" if i["location"].strip().lower() == "with me" else i["location"]
        m = None if i["size"] else re.fullmatch(r"(.*\S)\s+(M\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?){1,2})", i["name"])
        if m:  # "Insert M3x4.5x4": the size was written in the name
            i["name"], i["size"] = m[1], m[2]
    locs = [{"code": str(x["code"]), "about": str(x.get("about", "")), "away": bool(x.get("away")), "at": str(x.get("at", ""))} for x in d.get("location", []) if x.get("code") and str(x["code"]).strip().lower() != "with me"]
    return {"items": items, "locations": locs}


def natural(s):
    return [(0, float(t), "") if re.fullmatch(r"\d+(?:\.\d+)?", t) else (1, 0.0, t) for t in re.findall(r"\d+(?:\.\d+)?|[^\d]+", str(s).lower())]


def _text(d):
    out = [HEAD.rstrip("\n")]
    for x in sorted(d["locations"], key=lambda x: natural(x["code"])):
        out += ["", "[[location]]", f"code = {_tq(x['code'])}"] + ([f"about = {_tq(x['about'])}"] if x.get("about") else []) + ([f"at = {_tq(x['at'])}"] if x.get("at") else []) + (["away = true"] if x.get("away") else [])
    parts = {}
    for i in sorted(d["items"], key=lambda i: (natural(i["location"]), i["location"])):
        parts.setdefault(part(i), []).append(i)
    for ps in sorted(parts.values(), key=lambda ps: (ps[0]["category"].lower(), ps[0]["name"].lower(), natural(ps[0]["size"]), ps[0]["owner"].lower())):
        i = {k: next((x[k] for x in ps if x.get(k)), "") for k in FIELDS}
        many = len(ps) > 1
        out += ["", "[[item]]"] + [f"{k} = {_tq(i[k])}" for k in FIELDS if i.get(k) and not (many and k in ("qty", "location"))]
        if many:
            out += ["places = ["] + [f"  {{ where = {_tq(x['location'] or 'With me')}, qty = {_tq(x['qty'])} }}," for x in ps] + ["]"]
    return "\n".join(out) + "\n"


def _write(path, d):
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(_text(d))
    os.replace(tmp, path)


def key(i):
    return "|".join(str(i.get(k, "")).strip().lower() for k in ("name", "size", "location", "owner"))


def part(i):
    """The same thing of the same owner, wherever it is."""
    return "|".join(str(i.get(k, "")).strip().lower() for k in ("name", "size", "owner"))


SHARED = ("category", "low", "part_number", "link", "price", "notes")  # said once for a part, whatever its places


def _share(d, i):
    for x in d["items"]:
        if x is not i and part(x) == part(i):
            x.update({k: i[k] for k in SHARED})


def size_of(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    m = re.fullmatch(r"[mM](\d+(?:\.\d+)?)(?:\s*[xX×*]\s*(\d+(?:\.\d+)?)(?:\s*[xX×*]\s*(\d+(?:\.\d+)?))?(?:\s*mm)?)?", s)
    return (f"M{m.group(1)}" + "".join(f"x{g}" for g in m.groups()[1:] if g)) if m else s


def place(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s.upper() if re.fullmatch(r"[A-Za-z]{1,2}-?\d{1,3}", s) else s


UNITS = {"kg": 1000, "g": 1, "L": 1000, "ml": 1, "m": 1}
KIND = {"kg": "weight", "g": "weight", "L": "volume", "ml": "volume", "m": "length"}


def unit(q):
    m = re.search(r"[a-z]+$", str(q or ""), re.I)
    return m[0] if m else ""


def _num(q):
    return float(re.sub(r"[^\d.]", "", q) or 0)


def _plus(a, b):
    """Two amounts together: 2 and 3, >20 and 5, 500 g and 1 kg."""
    ua, ub = unit(a), unit(b)
    u = ua if UNITS.get(ua, 0) >= UNITS.get(ub, 0) else ub
    if KIND.get(ua) != KIND.get(ub):
        raise StockError(f"{a} and {b} can't be added up: use the same unit")
    n = sum(_num(q) * UNITS.get(unit(q), 1) for q in (a, b)) / UNITS.get(u, 1)
    return (">" if ">" in a + b else "") + f"{round(n, 3):.15g}" + (f" {u}" if u else "")


def qty_of(v, was=""):
    """'7' stays 7, '>10' and '10+' are '>10', '2.5kg' is '2.5 kg'. was: the amount before, whose unit a bare number keeps."""
    s = str(v or "").strip().replace(" ", "")
    if unit(was) and re.fullmatch(r">?\d+(\.\d+)?\+?", s):
        s = s.rstrip("+") + unit(was) if not s.endswith("+") else ">" + s[:-1] + unit(was)
    m = re.fullmatch(r"(>?)(\d+(?:\.\d+)?)(kg|g|ml|l|m)", s, re.I)
    if m:
        return f"{m[1]}{float(m[2]):.15g} " + ("L" if m[3].lower() == "l" else m[3].lower())
    if re.fullmatch(r">\d+|\d+\+", s):
        return ">" + str(int(s.strip(">+")))
    if not re.fullmatch(r"\d+", s):
        raise StockError("Quantity: a number, >10 for more than 10, or an amount such as 2.5 kg or 3 m")
    return str(int(s))


def _clean(f):
    i = {k: re.sub(r"\s+", " ", str(f.get(k) or "")).strip() for k in FIELDS}
    if not i["name"]:
        raise StockError("What is it? The name is required")
    i["size"], i["location"], i["qty"], i["category"] = size_of(i["size"]), place(i["location"]), qty_of(i["qty"] or "0"), i["category"] or "Other"
    i["owner"] = i["owner"].replace(",", " ").strip()  # empty: yours; else whose it is (a club, a lab)
    if i["owner"].lower() in ("personal", "mine", "me", "my stock"):
        i["owner"] = ""
    if i["location"].lower() == "with me":
        i["location"] = ""
    if i["low"]:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:kg|g|ml|l|m)?", i["low"], re.I)
        if not m:
            raise StockError("Low limit: a number")
        i["low"] = f"{float(m[1]):.15g}" if float(m[1]) else ""
    return i


def _title(i):
    return " ".join(x for x in (i["name"], i["size"]) if x)


def _know(d, code):
    """The label as it is written in the list of locations; a new one is added there."""
    have = next((x["code"] for x in d["locations"] if x["code"].lower() == code.lower()), None)
    if code and have is None:
        d["locations"].append({"code": code, "about": "", "away": False, "at": ""})
    return have or code


def _find(d, k):
    i = next((x for x in d["items"] if key(x) == str(k or "").strip().lower()), None)
    if i is None:
        raise StockError("That item is not in the list any more: reload the page")
    return i


def apply(root, op, f):
    """One change from the page. Returns the message to show."""
    with _lock:
        if op == "create":
            base = str(f.get("folder") or "")
            if base not in parents(root):
                raise StockError("Pick one of the folders above this project")
            folder = os.path.join(base, "workshop")
            path = os.path.join(folder, "stock.toml")
            if os.path.exists(path):
                raise StockError("There is a stock list there already")
            os.makedirs(folder, exist_ok=True)
            _write(path, {"items": [], "locations": []})
            _later(path, "start the stock list")
            return "Stock list created"
        path = find(root)
        if not path:
            raise StockError("No stock list yet")
        d = load(path)
        msg = globals().get("_op_" + op, _unknown)(d, f)
        _write(path, d)
        _later(path, msg)
        return msg


def _unknown(d, f):
    raise StockError("unknown action")


def _op_item(d, f):
    """One pile, in the place it is in."""
    new, old = _clean(f), _find(d, f["orig"]) if f.get("orig") else None
    if any(key(x) == key(new) and x is not old for x in d["items"]):
        raise StockError(f"{_title(new)} is already in the list{' in ' + new['location'] if new['location'] else ''}: change that one")
    _know(d, new["location"])
    if old is None:
        d["items"].append(new)
        return f"add {_title(new)}"
    old.update(new)
    _share(d, old)
    return f"edit {_title(new)}"


def _op_part(d, f):
    """A part with all its places: [{location, qty, owner}, ...]. What the form says replaces what was there;
    a place given to another owner joins what that owner has of it."""
    places, orig = f.get("places") or [], str(f.get("orig") or "").strip().lower()
    if not places:
        raise StockError("Where is it? One place at least")
    new, was = [], next((str(x.get("qty")).strip() for x in places if unit(str(x.get("qty")).strip())), "")
    for x in places:  # 3 kg here and 2 there: both in kg
        try:
            new.append(_clean({**f, "location": x.get("location"), "qty": qty_of(x.get("qty") or "0", was), "owner": x.get("owner", f.get("owner", ""))}))
        except StockError as e:
            raise StockError(f"{x.get('location') or 'With me'}: {e}" if str(e).startswith("Quantity") else str(e))
    seen = set()
    for i in new:
        if key(i) in seen:
            raise StockError(f"{i['location'] or 'With me'} is there twice: put them together")
        seen.add(key(i))
    old = [x for x in d["items"] if part(x) == orig] if orig else []
    if orig and not old:
        raise StockError("That item is not in the list any more: reload the page")
    renamed = not old or key({**old[0], "location": "", "owner": ""}) != key({**new[0], "location": "", "owner": ""})
    if renamed and any(part(x) == part(i) and part(x) != orig for x in d["items"] for i in new):
        raise StockError(f"{_title(new[0])} is in the list already: add the place there, with Edit")
    d["items"] = [x for x in d["items"] if not any(x is o for o in old)]
    for i in new:
        have = [x for x in d["items"] if part(x) == part(i)]
        there = next((x for x in have if key(x) == key(i)), None)
        i["location"] = _know(d, i["location"])
        if there:
            there["qty"] = _plus(there["qty"], i["qty"])
            continue
        if have:
            i.update({k: have[0][k] for k in SHARED})
        d["items"].append(i)
    return f"{'edit' if orig else 'add'} {_title(new[0])}"


def _op_many(d, f):
    """A pasted list: new items are added, ones already there get the new count."""
    rows, notes = [], {}
    for x in f.get("items") or []:
        r = _clean(x)
        if "notes" in x:  # written in the preview: it is for the part, whatever its places
            notes[part(r)] = r["notes"]
        same = next((y for y in rows if key(y) == key(r)), None)
        if same:  # the same line twice in one list: counted together
            same["qty"] = _plus(same["qty"], r["qty"])
        else:
            rows.append(r)
    if not rows:
        raise StockError("Nothing to add")
    added = 0
    for r in rows:
        have = next((x for x in d["items"] if key(x) == key(r)), None)
        r["location"] = _know(d, r["location"])
        if have:
            have["qty"] = r["qty"]
        else:
            same = next((x for x in d["items"] if part(x) == part(r)), None)
            if same:  # one more place of a part that is there
                r.update({k: same[k] for k in SHARED})
            d["items"].append(r)
            added += 1
    for i in d["items"]:
        i["notes"] = notes.get(part(i), i["notes"])
    return ", ".join(x for x in (f"add {added} item{'s' if added != 1 else ''}" if added else "", f"update {len(rows) - added}" if len(rows) > added else "") if x)


def _op_qty(d, f):
    i = _find(d, f.get("key"))
    old, i["qty"] = i["qty"], qty_of(f.get("qty"), i["qty"])
    return f"{_title(i)}: {old} to {i['qty']}"


def _op_delete(d, f):
    k = str(f.get("part") or "").strip().lower()
    gone = [x for x in d["items"] if part(x) == k]
    if not gone:
        raise StockError("That item is not in the list any more: reload the page")
    d["items"] = [x for x in d["items"] if part(x) != k]
    return f"remove {_title(gone[0])}"


def _op_location(d, f):
    orig, code, about = str(f.get("orig") or ""), place(f.get("code")), str(f.get("about") or "").strip()
    away = f.get("away") in (True, "true", "on", "1")  # not at your place: a club room, a lab
    if not code:
        raise StockError("The label is required (e.g. A2)")
    if code.lower() == "with me":
        raise StockError("With me is what a part without a label says already: pick another label")
    if any(x["code"].lower() == code.lower() and x["code"] != orig for x in d["locations"]):
        raise StockError(f"{code} already exists")
    at = str(f.get("at") or "").strip()  # where the box itself is: With me, or another location
    if at.lower() == "with me":
        at = "With me"
    elif at:
        at = place(at)
        up, seen = at, set()
        while up and up.lower() not in seen:
            if up.lower() in (code.lower(), orig.lower()):
                raise StockError(f"{code} can't be inside itself")
            seen.add(up.lower())
            up = next((x["at"] for x in d["locations"] if x["code"].lower() == up.lower()), "")
        at = _know(d, at)
    if not orig:
        d["locations"].append({"code": code, "about": about, "away": away, "at": at})
        return f"add location {code}"
    x = next((x for x in d["locations"] if x["code"] == orig), None)
    if x is None:
        raise StockError(f"no location {orig}")
    for i in d["items"]:
        if i["location"].lower() == orig.lower():
            i["location"] = code
    for y in d["locations"]:
        if y["at"].lower() == orig.lower():
            y["at"] = code
    moved = x["at"] != at and (x["code"], x["about"], x["away"]) == (code, about, away)
    x.update({"code": code, "about": about, "away": away, "at": at})
    box = any(y["at"] and y["code"].lower() == at.lower() for y in d["locations"])  # another box, not a place
    return (f"{code} is {'with me' if at == 'With me' else ('in ' if box else 'at ') + at}" if at else f"{code}: place cleared") if moved else f"edit location {code}"


def _op_location_delete(d, f):
    code = str(f.get("code") or "")
    n = sum(i["location"].lower() == code.lower() for i in d["items"])
    if n:
        raise StockError(f"{code} still holds {n} item{'s' if n != 1 else ''}: move them first")
    inside = [x["code"] for x in d["locations"] if x["at"].lower() == code.lower()]
    if inside:
        raise StockError(f"{', '.join(inside)} {'is' if len(inside) == 1 else 'are'} there: say where {'it is' if len(inside) == 1 else 'they are'} now first")
    d["locations"] = [x for x in d["locations"] if x["code"] != code]
    return f"remove location {code}"


# ---------------------------------------------------------------- git: several quick clicks become one commit
def _git(folder, *a):
    return subprocess.run(["git", *a], cwd=folder, capture_output=True, text=True, timeout=30)


def _later(path, msg):
    global _timer
    _pending.append((path, msg))
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(6, flush)
    _timer.daemon = True
    _timer.start()


def flush():
    with _lock:
        todo, _pending[:] = list(_pending), []
        for path in dict.fromkeys(p for p, _ in todo):
            msgs, folder = [m for p, m in todo if p == path], os.path.dirname(path)
            try:
                if _git(folder, "rev-parse", "--is-inside-work-tree").returncode:
                    _git(folder, "init", "-q")
                head = msgs[0] if len(msgs) == 1 else f"{len(msgs)} changes"
                _git(folder, "add", "stock.toml")
                _git(folder, "commit", "-q", "-m", "stock: " + head, *(["-m", "\n".join("- " + m for m in msgs)] if len(msgs) > 1 else []), "--", "stock.toml")
            except (OSError, subprocess.TimeoutExpired):
                pass  # no git here: the file itself is saved


atexit.register(flush)


def data(root):
    path = find(root)
    if not path:
        return {"found": False, "folders": parents(root)}
    return {"found": True, "path": os.path.relpath(path, root), **load(path)}
