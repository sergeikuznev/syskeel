"""
docserve.py - serve the system map and accept edits from it.

    python3 tools/syskeel/keel.py serve [--port 8765] [--no-push] [--interval 60] [--no-open]

Binds to 127.0.0.1 only. Share it with your own devices through Tailscale:
    tailscale serve --bg 8765

What it does while running:
  - every --interval seconds: pulls from GitHub (fast-forward only), rebuilds the
    model when any input changed, refreshes GitHub issues every 5 minutes;
  - serves the page, docs/media files, and /api/version (the page polls it and
    offers a reload when something changed);
  - accepts the forms on the page: records (keel.py op_* functions) and the model
    editor (docedit.py: Setup, parts, wiring), then commits and pushes.

It refuses to write a file that has uncommitted changes in this working copy,
so it never commits half of your own edits.
"""

import difflib
import errno
import hashlib
import json
import mimetypes
import queue
import os
import re
import shutil
import subprocess
import tempfile
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import docedit
import docmodel
import docstock

doc = sys.modules.get("__main__")

RATES_TTL = 3 * 3600
_rates_lock = threading.Lock()


def live_rates(force=False):
    """1 USD and 1 CNY in ringgit from open.er-api.com (free, no key). Cached in memory and in
    ~/.config/syskeel/rates.json, so an offline start still has the last known rates (marked stale)."""
    import urllib.request
    path = os.path.join(os.path.expanduser("~"), ".config", "syskeel", "rates.json")
    if not os.path.exists(path) and os.path.exists(path.replace("syskeel", "doc-kit")):  # cached before the rename
        os.makedirs(os.path.dirname(path), exist_ok=True); shutil.copy2(path.replace("syskeel", "doc-kit"), path)
    with _rates_lock:
        cached = None
        try:
            cached = json.load(open(path))
        except (OSError, ValueError):
            pass
        if cached and not force and time.time() - cached.get("fetched", 0) < RATES_TTL:
            return cached | {"stale": False}
        try:
            with urllib.request.urlopen("https://open.er-api.com/v6/latest/MYR", timeout=8) as r:
                d = json.loads(r.read().decode())
            out = {"USD": round(1 / d["rates"]["USD"], 4), "CNY": round(1 / d["rates"]["CNY"], 4),
                   "updated": d.get("time_last_update_utc", ""), "source": "open.er-api.com", "fetched": time.time()}
            os.makedirs(os.path.dirname(path), exist_ok=True)
            json.dump(out, open(path, "w"))
            return out | {"stale": False}
        except Exception:
            return cached | {"stale": True} if cached else None

  # keel.py, which imports this module


class Server:
    def __init__(self, root, push=True, interval=60):
        self.root, self.push, self.interval = root, push, interval
        self.lock = threading.RLock()
        self.model, self.page, self.version, self.error = None, b"", "", None
        self.issues, self.issue_error, self.issues_at = self._saved_issues() + (0,)
        self.issue_edits, self.issue_lock = 0, threading.Lock()
        self.inputs = None
        self.log = []
        # network work (git push, GitHub calls) runs one job at a time in the background, so saving is instant
        self.jobs, self.pending, self.sync_error, self.push_wanted = queue.Queue(), 0, None, False
        self.model_json = b"{}"
        self.want_status, self.issue_jobs, self.repo = {}, 0, {}
        threading.Thread(target=self._repo_info, daemon=True).start()
        threading.Thread(target=self.worker, daemon=True).start()

    def _issue_file(self):
        key = hashlib.sha1(os.path.realpath(self.root).encode()).hexdigest()[:12]
        return os.path.join(os.path.expanduser("~"), ".config", "syskeel", f"issues-{key}.json")

    def _saved_issues(self):
        """The issues of the last run, so the page opens with them while GitHub is asked again."""
        try:
            with open(self._issue_file(), encoding="utf-8") as f:
                return json.load(f), None
        except (OSError, ValueError):
            return [], "loading"

    def fetch_issues(self):
        """Ask GitHub for the issues. Takes seconds, so it never holds self.lock: pages and edits go on meanwhile."""
        with self.issue_lock:
            if time.time() - self.issues_at <= ISSUE_EVERY:
                return
            edits = self.issue_edits
            try:
                issues, error = docmodel.fetch_issues(self.root)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                issues, error = [], "GitHub did not answer" if isinstance(e, subprocess.TimeoutExpired) else str(e)
            with self.lock:
                if edits != self.issue_edits:  # changed on the page while GitHub answered: this answer is old
                    return
                self.issues_at, self.issue_error = time.time(), error
                if error:
                    return  # keep the issues known so far
                self.issues = issues
            try:
                os.makedirs(os.path.dirname(self._issue_file()), exist_ok=True)
                with open(self._issue_file() + ".new", "w", encoding="utf-8") as f:
                    json.dump(issues, f)
                os.replace(self._issue_file() + ".new", self._issue_file())
            except OSError:
                pass

    def _repo_info(self):
        try:
            r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner,defaultBranchRef"], cwd=self.root,
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0:
                j = json.loads(r.stdout)
                self.repo = {"slug": j.get("nameWithOwner", ""), "branch": (j.get("defaultBranchRef") or {}).get("name", "main")}
        except Exception:
            pass

    def later(self, label, fn):
        self.pending += 1
        self.jobs.put((label, fn))

    def worker(self):
        while True:
            label, fn = self.jobs.get()
            try:
                fn()
            except Exception as e:
                self.sync_error = f"{time.strftime('%H:%M:%S')} {label}: {e}"
                self.note(f"sync failed: {label}: {e}")
            finally:
                self.pending -= 1

    def want_push(self):
        if not (self.push and self.git("remote").stdout.strip()) or self.push_wanted:
            return
        self.push_wanted = True

        def job():
            self.push_wanted = False
            if self._push() is False:
                raise RuntimeError("git push failed; the commit is kept on this computer and is pushed with the next change")
        self.later("push", job)

    # ---------------------------------------------------------------- git
    def git(self, *args, check=False):
        r = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        if check and r.returncode:
            raise doc.OpError(f"git {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}")
        return r

    def note(self, msg):
        stamp = time.strftime("%H:%M:%S")
        self.log = (self.log + [f"{stamp} {msg}"])[-50:]
        print(f"  {stamp} {msg}", flush=True)

    def pull(self):
        if not self.git("remote").stdout.strip():
            return
        self.git("fetch", "--quiet")  # network, outside the lock
        behind = self.git("rev-list", "--count", "HEAD..@{u}").stdout.strip()
        if behind and behind != "0":
            with self.lock:
                r = self.git("merge", "--ff-only", "--quiet", "@{u}")
            self.note(f"pulled {behind} commit(s)" if r.returncode == 0 else
                      f"could not fast-forward ({r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'local changes'})")

    # ---------------------------------------------------------------- model
    def _fingerprint(self):
        h = hashlib.sha1()
        bases = ["docs", "firmware", "ros2_ws", "software", "tools"]
        try:
            cfg = docmodel.load_config(self.root)
            bases += list(cfg["ros"]["paths"]) + [os.path.dirname(b.get("ioc", "")) for b in cfg["board"]]
        except docmodel.ModelError:
            pass
        for base in dict.fromkeys(b for b in bases if b):
            top = os.path.join(self.root, base)
            for dirpath, dirs, files in os.walk(top):
                dirs[:] = [d for d in dirs if d not in (".git", "build", "install", "log", "Debug", "Release", "Drivers", "Middlewares")]
                for f in files:
                    if f in ("system.html", "report.html") or f.endswith((".o", ".elf", ".bin", ".map")):
                        continue
                    try:
                        st = os.stat(os.path.join(dirpath, f))
                    except OSError:
                        continue
                    h.update(f"{dirpath}/{f}:{st.st_mtime_ns}:{st.st_size}".encode())
        return h.hexdigest()

    def rebuild(self, force=False, issues=True):
        """issues=False: never wait for GitHub (used while a request waits for the answer)."""
        due = issues and time.time() - self.issues_at > ISSUE_EVERY
        if due:
            self.fetch_issues()
        with self.lock:
            fp = self._fingerprint()
            if not force and fp == self.inputs and not due:
                return False
            try:
                m = docmodel.build(self.root)
                docmodel.collect_extras(self.root, m, with_issues=False)
                m["issues"], m["issue_error"] = self.issues, self.issue_error
                docmodel.collect_extras_link_issues(m)
                m["served"] = {"push": self.push, "commit": self.git("rev-parse", "--short", "HEAD").stdout.strip(),
                               "firmware": self.git("describe", "--always", "--dirty").stdout.strip(),
                               "labels": doc.subsystems(), "prefixes": [(r[0], r[1]) for r in doc.subsystem_rows()],
                               "setup": docedit.setup_info(self.root, m), "checklist": doc.checklist_sections(),
                               "history": (lambda h: {"undo": [c["subj"] for c in h[0][-30:]][::-1], "redo": [c["subj"] for c in h[1][-30:]][::-1]})(self.history()),
                               "repo": self.repo,
                               "procedures": sorted(os.listdir(os.path.join(self.root, "docs", "procedures")))
                               if os.path.isdir(os.path.join(self.root, "docs", "procedures")) else []}
                data = json.dumps({k: v for k, v in m.items() if k != "built"}, sort_keys=True, default=list)
                here = os.path.dirname(os.path.abspath(docmodel.__file__))
                tpl = os.stat(os.path.join(here, "docmodel_page.html"))  # a newer page template also counts
                version = hashlib.sha1((data + str(tpl.st_mtime_ns)).encode()).hexdigest()[:12]
                if version != self.version:
                    m["version"] = version
                    self.model, self.version, self.error = m, version, None
                    self.page = docmodel.page(m).encode()
                    self.model_json = json.dumps(m, default=list).encode()
                    self.note(f"model rebuilt (version {version})")
            except (docmodel.ModelError, docedit.EditError) as e:
                self.error = str(e)
                self.note(f"model error: {e}")
            self.inputs = fp
            return True

    def loop(self):
        last_pull = time.time()
        try:
            self.rebuild()  # the page is open already; the issues from GitHub follow
        except Exception as e:
            self.note(f"background update failed: {e}")
        while True:
            time.sleep(min(self.interval, ISSUE_EVERY))
            try:
                if time.time() - last_pull >= self.interval:  # git pull every --interval; GitHub issues every ISSUE_EVERY
                    self.pull()
                    last_pull = time.time()
                self.rebuild()
            except Exception as e:  # keep serving whatever happens
                self.note(f"background update failed: {e}")

    # ---------------------------------------------------------------- writes
    def guard(self, paths):
        for pth in paths:
            relp = os.path.relpath(pth, self.root)
            st = self.git("status", "--porcelain", "--", relp).stdout.strip() if os.path.exists(pth) else ""
            if st and not st.startswith("??"):  # an untracked file has nothing of yours to lose
                raise doc.OpError(f"{relp} has uncommitted changes in {self.root}. Commit or stash them first, "
                                  f"so the page does not commit half of your edit.")

    def _facts(self):
        """Regenerate <name>_facts.sysml, as the pre-commit hook would; returns its path if it changed."""
        try:
            m = docmodel.build(self.root)
        except docmodel.ModelError:
            return None
        path = os.path.join(self.root, "docs", "model", f"{m['name']}_facts.sysml")
        text = docmodel.facts_sysml(m)
        if os.path.exists(path) and open(path, encoding="utf-8").read() == text:
            return None
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def commit(self, paths, message):
        facts = self._facts()
        if facts and facts not in paths:
            paths = list(paths) + [facts]
        rels = [os.path.relpath(x, self.root) for x in paths]
        self.git("add", "--", *rels, check=True)
        # the page has already shown the problems this change adds, so the commit check is not run again
        who = getattr(self, "who", None)
        author = ["--author", f"{who[0]} <{who[1] if '@' in who[1] else who[1] + '@tailscale'}>"] if who and who[1] else []
        r = self.git("commit", "--no-verify", *author, "-m", message, "--", *rels)
        if r.returncode:
            raise doc.OpError("commit stopped: " + (r.stdout + r.stderr).strip()[-800:])
        self.want_push()
        self.note(f"committed: {message}")
        return "queued" if self.push and self.git("remote").stdout.strip() else None

    def apply(self, op, f, dry, who=None):
        """Run one form. dry=True returns the preview only. who = (name, login) from Tailscale, if any."""
        D = doc
        self.who = who
        if op in ("undo", "redo"):
            return self.undo(dry, redo=op == "redo")
        lines = lambda k: [x.strip() for x in str(f.get(k, "")).splitlines() if x.strip()]
        need = lambda k: (str(f.get(k, "")).strip() or (_ for _ in ()).throw(D.OpError(f"'{k}' is required")))
        warnings, msg = [], ""
        if op.startswith("issue_"):
            return self.issue_op(op, f, dry)
        if op in ("media_folder", "media_move", "media_folder_delete"):
            return self.media_op(op, f, dry)
        if op == "idea" or op == "bug":
            if op == "idea":
                body, labels = D.issue_body("idea", {"what": lines("what"), "why": lines("why"), "sub": need("sub"),
                                                    "prio": f.get("prio") or "should", "questions": lines("questions")})
            else:
                body, labels = D.issue_body("bug", {"happened": lines("happened"), "expected": lines("expected"),
                                                   "steps": lines("steps"), "sub": need("sub"), "firmware": f.get("firmware", ""),
                                                   "evidence": lines("evidence")})
            title = need("title")
            preview = f"Title:  {title}\nLabels: {', '.join(labels)}\n\n{body}"
            if dry:
                return {"preview": preview, "warnings": warnings, "target": "GitHub issue"}
            def job():
                num, url = D.gh_create_issue(title, body, labels)
                self.note(f"created issue #{num}")
                self.issues_at = 0
                self.rebuild(force=True)
            self.later("create issue", job)
            return {"message": "Issue added · creating it on GitHub", "version": self.version}
        if op == "req":
            shall = need("shall")
            warnings = D.req_text_problems(shall)
            writes, preview, rid = D.op_requirement(need("prefix"), shall, need("rationale"), f.get("method") or "T",
                                                    f.get("status") or "Draft")
            msg = f"doc: add requirement {rid}"
        elif op == "test":
            writes, preview = D.op_test(need("rid"), need("result"), need("measured"), f.get("evidence", "").strip(),
                                        f.get("date") or D.today())
            msg = f"doc: test {f['rid'].upper()} {f['result'].lower()}"
        elif op == "fault":
            req = f.get("req", "").strip()
            if req and D.req_link_problem(req):
                warnings.append(D.req_link_problem(req))
            writes, preview, fid = D.op_fault(need("failure"), need("effect"), need("detection"), need("response"),
                                              need("recovery"), need("sev"), req, str(f.get("sub") or "").strip())
            msg = f"doc: add fault {fid}"
        elif op == "decision":
            opts = []
            for o in f.get("options") or []:
                if str(o.get("name", "")).strip():
                    opts.append((o["name"].strip(), [x.strip() for x in o.get("pros", "").splitlines() if x.strip()],
                                 [x.strip() for x in o.get("cons", "").splitlines() if x.strip()]))
            writes, preview, notes = D.op_decision(need("title"), f.get("status") or "Accepted", f.get("related", "").strip(),
                                                   f.get("supersedes", "").strip(), lines("context"), opts,
                                                   need("decision"), need("factor"), lines("consequences"), f.get("num") or None)
            warnings += notes
            msg = f"doc: decision {os.path.basename(writes[0][0])[:3]}" + (" edited" if f.get("num") else "")
        elif op == "update_req" and f.get("field") == "subsystem":  # Edit › Subsystem: the move
            rid = need("rid").upper()
            writes, new = D.op_move_requirement(rid, need("prefix"))
            preview = f"{rid} -> {new}\n" + "\n".join(self._show(w[0]) for w in writes)
            msg = f"doc: move {rid} to {new}"
        elif op == "update_req":
            rid = need("rid").upper()
            row = D._req_row(rid)
            new, field = list(row), need("field")
            if field == "status":
                val = need("value")
                new[4] = val
                change = f"Status: {row[4]} -> {val}"
                if val == "Deleted":
                    change += f" ({need('why')})"
            elif field == "text":
                val = need("value")
                warnings = D.req_text_problems(val)
                new[1] = D.cell(val)
                change = f'Requirement: was "{row[1]}"'
                if row[4] == "Verified" and f.get("retest", True):
                    new[4] = "Approved"
                    change += "; status Verified -> Approved (retest needed)"
            elif field == "rationale":
                new[2] = D.cell(need("value"))
                change = f'Rationale: was "{row[2]}"'
            else:
                new[3] = need("value")
                change = f"Method: {row[3]} -> {new[3]}"
            if new == row:
                raise D.OpError("No change.")
            writes = D.op_update_requirement(rid, new, change)
            preview = f"before: {D.join_row(row)}\nafter:  {D.join_row(new)}\nlog:    {change}"
            msg = f"doc: update {rid} ({change[:60]})"
        elif op == "move_req":
            rid = need("rid").upper()
            writes, new = D.op_move_requirement(rid, need("prefix"))
            preview = f"{rid} -> {new}\n" + "\n".join(self._show(w[0]) for w in writes)
            msg = f"doc: move {rid} to {new}"
        elif op == "update_fault":
            fid = need("fid").upper()
            row = D._fault_row(fid)
            new = list(row)
            for i, k in enumerate(["failure", "effect", "detection", "response", "recovery"], 1):
                if k in f:
                    new[i] = D.cell(str(f[k]).strip())
            if "sev" in f:
                new[6] = f["sev"]
            if "sub" in f:
                new[8] = str(f["sub"]).strip().upper()
            if "req" in f:
                new[7] = str(f["req"]).strip().upper()
                if new[7] and D.req_link_problem(new[7]):
                    warnings.append(D.req_link_problem(new[7]))
            if new == row:
                raise D.OpError("No change.")
            writes = D.op_update_fault(fid, new)
            preview = f"before: {D.join_row(row)}\nafter:  {D.join_row(new)}"
            msg = f"doc: update {fid}"
        elif op == "procedure":
            st = f.get("steps")
            steps = [{"text": str(x.get("text") or "").strip(), "photo": str(x.get("photo") or "").strip()} for x in st] if isinstance(st, list) else lines("steps")
            writes, preview = D.op_procedure(need("title"), f.get("applies", "").strip(), f.get("duration", "").strip(),
                                             lines("needs"), steps, lines("warnings"), f.get("photo", "").strip())
            msg = f"doc: procedure {need('title')}"
        elif op == "check":
            sec = (f.get("new_section") or "").strip() if f.get("section") == "+new" else f.get("section", "")
            why = str(f.get("why") or "").strip()
            writes, preview = D.op_check(need("item"), why, sec or "")
            added = [l[6:] for l in preview.splitlines() if l.startswith("- [ ] ")]
            n = len(added)
            msg = (f"doc: checklist line ({added[0][:50]})" if n == 1 else f"doc: {n} checklist lines in {sec}") + (f"\n\nWhy: {why}" if why else "")
        elif op in ("doc_edit", "doc_delete"):  # free-text docs: procedures, docs/README.md, the devlog
            rel = need("file").replace("\\", "/")
            ok = rel in ("docs/README.md", "docs/devlog.md") or (rel.startswith("docs/procedures/") and rel.endswith(".md") and "/" not in rel[len("docs/procedures/"):])
            path = os.path.join(self.root, rel)
            if not ok or not os.path.isfile(path):
                raise doc.OpError(f"{rel} cannot be edited on the page")
            if op == "doc_edit":
                text = str(f.get("text") or "").replace("\r\n", "\n").rstrip() + "\n"
                if text.strip() == open(path, encoding="utf-8").read().strip():
                    raise doc.OpError("No change.")
                writes, preview, msg = [(path, text)], text[:400], f"doc: edit {os.path.basename(rel)}"
            else:
                if not rel.startswith("docs/procedures/"):
                    raise doc.OpError("Only procedures can be deleted")
                writes, preview, msg = [(path, None)], f"delete {rel}", f"doc: delete procedure {os.path.basename(rel)}"
        elif op == "check_delete":
            writes, preview = D.op_check_delete(need("section"), need("item"))
            msg = f"doc: remove checklist line ({need('item')[:50]})"
        elif op in ("log_entry", "log_delete"):
            idx = f.get("index")
            idx = int(idx) if str(idx or "").strip() not in ("", "None") else None
            writes, preview = D.op_log_entry(f.get("text", ""), str(f.get("date") or ""), idx, delete=op == "log_delete")
            msg = "doc: devlog" + (" (edit)" if idx is not None and op == "log_entry" else " (delete)" if op == "log_delete" else "")
        elif op == "log":
            writes, preview = D.op_log({k: lines(k) for k in ("done", "broke", "next", "media")})
            msg = "doc: devlog"
        elif op in docedit.LIB_OPS:
            writes, msg, notes = docedit.run_library(op, self.root, f)
            warnings += notes
            preview, _ = self._model_preview(writes, check=False)
            msg = "doc: " + msg
        elif op in docedit.OPS:
            writes, msg, notes = docedit.run(op, self.root, f, self.model)
            warnings += notes
            preview, extra = self._model_preview(writes)
            warnings += extra
            msg = "doc: " + msg
        elif op == "update_decision":
            num, field = need("num"), need("field")
            value = need("value")
            if field == "status" and value == "Superseded":
                value = f"Superseded by {need('by').zfill(3)}"
            writes = D.op_update_decision(num, field, value)
            preview = f"{field}: -> {value}"
            msg = f"doc: decision {str(num).zfill(3)} {field} -> {value}"
        else:
            raise D.OpError(f"unknown form {op}")
        inside = [w for w in writes if self._inside(w[0])]
        self.guard([w[0] for w in inside])
        if dry:
            return {"preview": preview, "warnings": warnings, "commit": bool(inside),
                    "target": ", ".join(self._show(w[0]) for w in writes)}
        with self.lock:
            for path, text in writes:
                if text is None:
                    if os.path.exists(path):
                        os.remove(path)
                else:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
            if inside:  # files git ignores (e.g. a parts folder listed in .gitignore) are written but not committed
                rels = [os.path.relpath(w[0], self.root) for w in inside]
                ign = set(self.git("check-ignore", "--", *rels).stdout.split())
                if ign:
                    warnings.append(f"{', '.join(sorted(ign))}: ignored by .gitignore, so saved on this computer only (not committed)")
                    inside = [w for w in inside if os.path.relpath(w[0], self.root) not in ign]
            inside = [w for w in inside if self.git("status", "--porcelain", "--", os.path.relpath(w[0], self.root)).stdout.strip()]
            pushed = self.commit([w[0] for w in inside], msg) if inside else None
            self.rebuild(force=True, issues=False)
            self.inputs = None
        tail = "" if not inside or pushed else " · not pushed (--no-push)"
        if writes and not inside:
            tail = " · outside the project, so not committed"
        return {"message": msg.splitlines()[0].replace("doc: ", "Saved: ") + tail, "version": self.version, "warnings": warnings}

    def gh(self, *args):
        r = subprocess.run(["gh", *args], cwd=self.root, capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise doc.OpError("GitHub: " + ((r.stderr or r.stdout).strip().splitlines() or ["failed"])[-1])
        return r.stdout

    def issue_op(self, op, f, dry):
        """Status, comments and deletion of GitHub issues (through gh; nothing is committed)."""
        n = int(f.get("number") or 0)
        iss = next((i for i in self.issues if i["number"] == n), None)
        if not n or iss is None:
            raise doc.OpError(f"no issue #{n}")
        api = f"repos/{{owner}}/{{repo}}/issues/{n}"
        if dry:
            return {"preview": f"#{n} {iss['title']}", "warnings": [], "target": "GitHub"}

        def set_project_status(st):
            """Also move the issue in its GitHub Project(s), when it is in one (needs the 'project' scope)."""
            q = ('query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){projectItems(first:5){nodes{id project{id '
                 'field(name:"Status"){... on ProjectV2SingleSelectField{id options{id name}}}}}}}}}')
            try:
                owner, repo = ((self.repo or {}).get("slug") or "/").split("/", 1)
                out = json.loads(self.gh("api", "graphql", "-f", f"query={q}", "-f", f"o={owner}", "-f", f"r={repo}", "-F", f"n={n}"))
                for it in out["data"]["repository"]["issue"]["projectItems"]["nodes"]:
                    fld = (it["project"] or {}).get("field") or {}
                    opt = next((o for o in fld.get("options", []) if o["name"].strip().lower() == st), None)
                    if opt:
                        m = ('mutation($p:ID!,$i:ID!,$f:ID!,$v:String!){updateProjectV2ItemFieldValue(input:{projectId:$p,itemId:$i,fieldId:$f,'
                             'value:{singleSelectOptionId:$v}}){projectV2Item{id}}}')
                        self.gh("api", "graphql", "-f", f"query={m}", "-f", f"p={it['project']['id']}", "-f", f"i={it['id']}", "-f", f"f={fld['id']}", "-f", f"v={opt['id']}")
            except Exception:
                pass

        def set_gh_status(st):
            """GitHub's own issue status (preview): set it by its id from the repo's planning statuses. True when it worked."""
            try:
                sts = json.loads(self.gh("api", "-H", "X-GitHub-Api-Version: 2026-03-10", "repos/{owner}/{repo}/planning-statuses"))
                name = next((x["name"] for x in sts if str(x.get("name", "")).strip().lower() == st), None)
                if name is None:
                    return False
                got = self.gh("api", "-X", "PATCH", "-H", "X-GitHub-Api-Version: 2026-03-10", api, "-f", f"status={name}", "--jq", ".status.name")
                return got.strip().lower() == st
            except Exception:
                return False

        def set_status(st):
            set_project_status(st)
            cur = next((i for i in self.issues if i["number"] == n), iss)
            labels = [l for l in cur["labels"] if l.startswith("status: ")]
            if st in docmodel.ISSUE_OPEN:
                if cur.get("gh_state", cur["state"]) == "closed":
                    self.gh("api", "-X", "PATCH", api, "-f", "state=open")
                cur["gh_state"] = "open"
                native = set_gh_status(st)
                new = [] if st == "backlog" or native else [f"status: {st}"]
                doc.ensure_labels(new)
                args = [x for l in labels if l not in new for x in ("--remove-label", l)] + [x for l in new if l not in labels for x in ("--add-label", l)]
                if args:
                    self.gh("issue", "edit", str(n), *args)
                cur["labels"] = [l for l in cur["labels"] if not l.startswith("status: ")] + new
            else:
                if labels:
                    self.gh("issue", "edit", str(n), *[x for l in labels for x in ("--remove-label", l)])
                    cur["labels"] = [l for l in cur["labels"] if not l.startswith("status: ")]
                reason = {"done": "completed", "not planned": "not_planned", "duplicate": "duplicate"}[st]
                try:
                    self.gh("api", "-X", "PATCH", api, "-f", "state=closed", "-f", f"state_reason={reason}")
                except doc.OpError:
                    if reason != "duplicate":
                        raise
                    doc.ensure_labels(["duplicate"])
                    self.gh("issue", "edit", str(n), "--add-label", "duplicate")
                    self.gh("api", "-X", "PATCH", api, "-f", "state=closed", "-f", "state_reason=not_planned")
                cur["gh_state"] = "closed"
        if op == "issue_status":
            st = f.get("status")
            if st not in docmodel.ISSUE_OPEN and st not in ("done", "not planned", "duplicate"):
                raise doc.OpError("unknown status")
            if st == "not planned":
                raise doc.OpError("Closing as not planned needs a reason: use Close as not planned and write why")
            self.want_status[n] = st

            def work():  # several quick changes: only the latest one is sent
                latest = self.want_status.pop(n, None)
                if latest:
                    set_status(latest)
            msg, then = f"#{n} → {st}", st
        elif op == "issue_comment":
            body = str(f.get("body") or "").strip()
            then = f.get("then") or ""
            if not body and not then:
                raise doc.OpError("Write a comment first")
            if then == "not planned" and not body:
                raise doc.OpError("Write the reason it is not planned")

            if then:
                self.want_status[n] = then

            def work():
                if body:
                    self.gh("issue", "comment", str(n), "--body", body)
                latest = self.want_status.pop(n, None)
                if latest:
                    set_status(latest)
            msg = f"#{n}: " + ", ".join(x for x in ("commented" if body else "", f"→ {then}" if then else "") if x)
        elif op == "issue_sub":  # swap the subsystem label
            sub = str(f.get("sub") or "").strip().lower()
            known = doc.subsystems()
            if sub not in known:
                raise doc.OpError(f"{sub} is not a subsystem")
            old = [l for l in iss["labels"] if l.lower() in known and l.lower() != sub]
            if sub in iss["labels"] and not old:
                raise doc.OpError("No change.")
            args = [x for l in old for x in ("--remove-label", l)] + (["--add-label", sub] if sub not in iss["labels"] else [])
            iss["labels"] = [l for l in iss["labels"] if l not in old] + ([sub] if sub not in iss["labels"] else [])

            def work():
                doc.ensure_labels([sub])
                self.gh("issue", "edit", str(n), *args)
            msg, then = f"#{n} → {sub.upper()}", None
        elif op == "issue_edit":  # title, the text sections of the form, subsystem and priority
            title = str(f.get("title") or "").strip()
            if not title:
                raise doc.OpError("The title is required")
            order = json.loads(f.get("order") or "[]")
            sub, prio = str(f.get("sub") or "").strip().lower(), str(f.get("prio") or "").strip().lower()
            parts = [str(f.get("pre") or "").strip()] if str(f.get("pre") or "").strip() else []
            for h in order:
                t = str(f.get("sec:" + h) or "").strip()
                if h.lower() == "subsystem" and sub:
                    t = sub
                if h.lower() == "priority" and prio:
                    t = prio
                parts.append(f"### {h}\n\n{t or '_No response_'}" if h else t)
            body = "\n\n".join(p for p in parts if p).strip()
            known, prios = doc.subsystems(), ("must", "should", "could")
            want = ([sub] if sub else []) + ([prio] if prio else [])
            drop = [l for l in iss["labels"] if (sub and l.lower() in known and l.lower() != sub) or (prio and l.lower() in prios and l.lower() != prio)]
            add = [l for l in want if l not in iss["labels"]]
            if title == iss["title"] and body == (iss.get("body") or "").strip() and not drop and not add:
                raise doc.OpError("No change.")
            args = ["--title", title, "--body", body] + [x for l in drop for x in ("--remove-label", l)] + [x for l in add for x in ("--add-label", l)]
            iss.update(title=title, body=body, labels=[l for l in iss["labels"] if l not in drop] + add)

            def work():
                if add:
                    doc.ensure_labels(add)
                self.gh("issue", "edit", str(n), *args)
            msg, then = f"#{n} edited", None
        elif op == "issue_delete":
            work, msg, then = (lambda: self.gh("issue", "delete", str(n), "--yes")), f"#{n} deleted", None
        else:
            raise doc.OpError(f"unknown issue operation {op}")
        if then:  # show it right away; GitHub catches up in the background
            was = iss["state"]
            iss.setdefault("gh_state", was)
            iss["status"], iss["state"] = then, "open" if then in docmodel.ISSUE_OPEN else "closed"
            if iss["state"] == "closed" and was != "closed":
                iss["closed"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if op == "issue_delete":
            self.issues = [i for i in self.issues if i["number"] != n]
        self.rebuild(force=True, issues=False)

        def job():
            try:
                work()
                self.note(msg)
            finally:
                self.issue_jobs -= 1
            if self.issue_jobs == 0:  # read GitHub back only when all issue changes are sent, so nothing flickers
                self.issues_at = 0
                self.rebuild(force=True)
        self.issue_jobs += 1
        self.issue_edits += 1
        self.later(f"issue #{n}", job)
        return {"message": msg, "version": self.version}


    def _inside(self, path):
        return os.path.realpath(path).startswith(os.path.realpath(self.root) + os.sep)

    def _show(self, path):
        return os.path.relpath(path, self.root) if self._inside(path) else path

    def history(self):
        """The page's changes, oldest first, folded into what is applied now and what can be redone."""
        rows = [l.split("\0") for l in reversed(self.git("log", "-400", "--format=%H%x00%s%x00%an%x00%cr").stdout.splitlines()) if l]
        applied, redo = [], []

        def take(stack, pred):
            for k in range(len(stack) - 1, -1, -1):
                if pred(stack[k]):
                    return stack.pop(k)
        for sha, subj, an, cr in rows:
            m = re.match(r"^doc: (undo|redo) ([0-9a-f]{7,40})\b", subj)
            if m:
                src, dst = (applied, redo) if m.group(1) == "undo" else (redo, applied)
                x = take(src, lambda c: c["sha"].startswith(m.group(2)))
                if x:
                    dst.append(x)
            elif subj.startswith('Revert "doc: '):  # undo of 0.4-0.6
                x = take(applied, lambda c: 'Revert "doc: ' + c["subj"] + '"' == subj)
                if x:
                    redo.append(x)
            elif subj.startswith("doc: "):
                applied.append({"sha": sha, "subj": subj[5:], "who": an, "when": cr})
                redo = []
        return applied, redo

    def undo(self, dry, redo=False):
        """Undo the newest applied page change, or redo the newest undone one (each step is a new commit)."""
        applied, back = self.history()
        stack = back if redo else applied
        if not stack:
            raise doc.OpError("Nothing to redo." if redo else "Nothing to undo: no change made by the page.")
        c = stack[-1]
        if dry:
            return {"preview": c["subj"], "target": c["sha"][:10], "warnings": []}
        with self.lock:
            files = [x for x in self.git("show", "--name-only", "--format=", c["sha"]).stdout.splitlines() if x.strip()]
            self.guard([os.path.join(self.root, x) for x in files if os.path.exists(os.path.join(self.root, x))])
            r = self.git("cherry-pick" if redo else "revert", "--no-commit", c["sha"])
            if r.returncode:
                self.git("cherry-pick" if redo else "revert", "--abort")
                self.git("reset", "--hard", "HEAD")
                raise doc.OpError(f"could not {'redo' if redo else 'undo'} '{c['subj']}': a later change touched the same lines")
            who = getattr(self, "who", None)
            author = ["--author", f"{who[0]} <{who[1] if '@' in who[1] else who[1] + '@tailscale'}>"] if who and who[1] else []
            msg = f"doc: {'redo' if redo else 'undo'} {c['sha'][:10]} {c['subj']}"
            r = self.git("commit", "--no-verify", "--allow-empty", *author, "-m", msg)
            if r.returncode:
                raise doc.OpError("commit stopped: " + (r.stdout + r.stderr).strip()[-400:])
            self.want_push()
            self.note(f"committed: {msg}")
            self.rebuild(force=True, issues=False)
        return {"message": f"{'Redone' if redo else 'Undone'}: {c['subj']}", "version": self.version}

    def _push(self):
        if not (self.push and self.git("remote").stdout.strip()):
            return None
        pr = self.git("push", "--quiet")
        if pr.returncode:  # someone pushed meanwhile: put ours on top and try once more
            self.git("fetch", "--quiet")
            with self.lock:
                ok = self.git("rebase", "--quiet", "@{u}").returncode == 0
                if not ok:
                    self.git("rebase", "--abort")
            if ok:
                pr = self.git("push", "--quiet")
        if pr.returncode:
            self.note("push failed: " + pr.stderr.strip()[-200:])
        return pr.returncode == 0

    def _model_preview(self, writes, check=True):
        """Diff of each file, plus the model problems this change would add or fix."""
        out = []
        for path, text in writes:
            relp = self._show(path)
            old = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
            if text is None:
                out.append(f"── {relp} (deleted)")
                continue
            diff = list(difflib.unified_diff(old, text.splitlines(), relp, relp, n=1, lineterm=""))[2:]
            out.append(f"── {relp}{' (new file)' if not old else ''}\n" + "\n".join(diff))
        if not check:
            return "\n\n".join(out), []
        norm = lambda xs: {re.sub(r":\d+:", ":", x) for x in xs}
        warn = []
        try:
            after = docmodel.build(self.root, {p: t for p, t in writes if t is not None})["problems"]
            before = (self.model or {}).get("problems", [])
            added, fixed = norm(after) - norm(before), norm(before) - norm(after)
            warn += [f"new model problem: {x}" for x in sorted(added)]
            warn += [f"fixes: {x}" for x in sorted(fixed)]
        except docmodel.ModelError as e:
            warn.append(f"the model would not build: {e}")
        return "\n\n".join(out), warn

    def media_dir(self, rel=""):
        """A folder inside docs/media (rel like 'tests/2026-11'); refuses anything that would leave it."""
        base = os.path.realpath(os.path.join(self.root, "docs", "media"))
        parts = [x for x in str(rel or "").replace("\\", "/").split("/") if x not in ("", ".")]
        if any(x == ".." or x.startswith(".") for x in parts):
            raise doc.OpError("folder names cannot start with a dot or be ..")
        full = os.path.realpath(os.path.join(base, *parts))
        if full != base and not full.startswith(base + os.sep):
            raise doc.OpError("that folder is outside docs/media")
        return full

    def media_op(self, op, f, dry):
        """Folders for media: create, move a file, delete an empty folder. Each is one commit."""
        base = self.media_dir()
        os.makedirs(base, exist_ok=True)
        tracked = lambda p: bool(self.git("ls-files", "--", os.path.relpath(p, self.root)).stdout.strip())
        if op == "media_folder":
            name = re.sub(r"[^\w.\- ]+", "_", str(f.get("name") or "")).strip(" ._")
            if not name:
                raise doc.OpError("Give the folder a name")
            path = os.path.join(self.media_dir(f.get("parent")), name)
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            if os.path.exists(path):
                raise doc.OpError(f"media/{rel} already exists")
            if dry:
                return {"preview": f"New folder docs/media/{rel}", "warnings": []}
            os.makedirs(path)
            keep = os.path.join(path, ".gitkeep")  # git keeps no empty folders
            open(keep, "w").close()
            with self.lock:
                self.commit([keep], f"doc: media folder {rel}")
                self.rebuild(force=True, issues=False)
            return {"message": f"Folder media/{rel} created", "folder": rel}
        if op == "media_move":
            src = os.path.realpath(os.path.join(base, str(f.get("file") or "")))
            if not src.startswith(base + os.sep) or not os.path.isfile(src):
                raise doc.OpError("that file is not in docs/media")
            dest_dir = self.media_dir(f.get("to"))
            dest = os.path.join(dest_dir, os.path.basename(src))
            if os.path.realpath(dest) == src:
                raise doc.OpError("It is already in that folder")
            if os.path.exists(dest):
                raise doc.OpError(f"a file named {os.path.basename(src)} is already in that folder")
            rel_src, rel_dest = (os.path.relpath(x, base).replace(os.sep, "/") for x in (src, dest))
            if dry:
                return {"preview": f"Move media/{rel_src} to media/{rel_dest}", "warnings": []}
            was = tracked(src)
            os.makedirs(dest_dir, exist_ok=True)
            os.rename(src, dest)  # the commit records the old path as deleted (git add on a removed, tracked path)
            with self.lock:
                self.commit([src, dest] if was else [dest], f"doc: move media/{rel_src} to media/{rel_dest}")
                self.rebuild(force=True, issues=False)
            return {"message": f"Moved to media/{rel_dest}", "file": rel_dest}
        if op == "media_folder_delete":
            path = self.media_dir(f.get("folder"))
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            if path == base or not os.path.isdir(path):
                raise doc.OpError("no such folder")
            left = [x for x in os.listdir(path) if x != ".gitkeep"]
            if left:
                raise doc.OpError(f"media/{rel} is not empty: move or delete its {len(left)} item(s) first")
            if dry:
                return {"preview": f"Delete the empty folder docs/media/{rel}", "warnings": []}
            keep = os.path.join(path, ".gitkeep")
            was = os.path.exists(keep) and tracked(keep)
            if os.path.exists(keep):
                os.remove(keep)
            os.rmdir(path)
            with self.lock:
                if was:
                    self.commit([keep], f"doc: delete media folder {rel}")
                self.rebuild(force=True, issues=False)
            return {"message": f"Folder media/{rel} deleted"}
        raise doc.OpError(f"unknown media operation {op}")

    def upload(self, name, data, folder_rel=""):
        safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(name)).strip("._") or "upload"
        stem, ext = os.path.splitext(safe)
        folder = self.media_dir(folder_rel)
        os.makedirs(folder, exist_ok=True)
        fname = f"{time.strftime('%Y-%m-%d')}_{stem}{ext.lower()}"
        n = 2
        while os.path.exists(os.path.join(folder, fname)):
            fname, n = f"{time.strftime('%Y-%m-%d')}_{stem}_{n}{ext.lower()}", n + 1
        path = os.path.join(folder, fname)
        with open(path, "wb") as fh:
            fh.write(data)
        rel = os.path.relpath(path, self.media_dir()).replace(os.sep, "/")
        with self.lock:
            self.commit([path], f"doc: add media {rel}")
            self.rebuild(force=True, issues=False)
        return {"file": rel, "message": f"Uploaded {rel}"}


CUR_STYLE = {"MYR": 2, "USD": 3, "CNY": 4}  # cellXfs index of each currency format (+3 = bold, for the total)


def xlsx(rows):
    """A one-sheet .xlsx from a list of rows (first row = header), standard library only."""
    import io
    import zipfile
    from xml.sax.saxutils import escape

    def col(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s
    sheet = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, v in enumerate(row):
            ref = f"{col(ci)}{ri}"
            if isinstance(v, dict) and ("n" in v or "f" in v):  # money: {"n": 12.5, "cur": "MYR"} or {"f": "SUM(H2:H9)", ...}
                st = CUR_STYLE.get(v.get("cur"), 0) + (3 if v.get("b") else 0)
                body = f"<f>{escape(v['f'])}</f>" if "f" in v else f"<v>{float(v['n'])}</v>"
                cells.append(f'<c r="{ref}" s="{st}">{body}</c>')
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                style = ' s="1"' if ri == 1 else ""
                cells.append(f'<c r="{ref}" t="inlineStr"{style}><is><t>{escape(str(v))}</t></is></c>')
        sheet.append(f'<row r="{ri}">{"".join(cells)}</row>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="BOM" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<numFmts count="3"><numFmt numFmtId="164" formatCode="[$RM-43E] #,##0.00"/><numFmt numFmtId="165" formatCode="[$US$-409]#,##0.00"/>'
        '<numFmt numFmtId="166" formatCode="[$\u00a5-804]#,##0.00"/></numFmts>'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="8"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="164" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/><xf numFmtId="165" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'
        '<xf numFmtId="166" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet)}</sheetData></worksheet>'}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def make_handler(S):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/system.html", "/index.html"):
                # a reload shows the current files: rebuild now if anything changed (no waiting for the next check),
                # and look for new commits on GitHub in the background (the reload banner appears if there are some)
                try:
                    S.rebuild(issues=False)
                except Exception as e:
                    S.note(f"rebuild failed: {e}")
                if time.time() - getattr(S, "pulled_at", 0) > 10:
                    S.pulled_at = time.time()
                    threading.Thread(target=lambda: (S.pull(), S.rebuild()), daemon=True).start()
                if not S.page:
                    return self.send(500, f"<pre>keel model failed:\n{S.error}</pre>", "text/html")
                return self.send(200, S.page, "text/html; charset=utf-8")
            m_ = re.match(r"^/api/issue/(\d+)$", path)
            if m_:
                return self.send(200, docmodel.issue_timeline(S.root, m_.group(1)))
            if path == "/api/rates":  # market rates for the BOM, ringgit per unit, cached for 3 hours
                r = live_rates()
                return self.send(200, r) if r else self.send(502, {"error": "live rates unavailable"})
            if path == "/api/kicad":
                import dockicad
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if not q.get("file"):
                    return self.send(200, {"files": dockicad.find_files(S.root)})
                try:
                    return self.send(200, dockicad.preview(S.root, q["file"][0], S.model))
                except dockicad.KicadError as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/stock":  # the workshop's stock list, shared by every project
                try:
                    return self.send(200, docstock.data(S.root))
                except (docstock.StockError, OSError) as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/version":
                return self.send(200, {"version": S.version, "error": S.error, "log": S.log[-8:], "pending": S.pending, "page": _page_code(), "root": S.root,
                                       "sync_error": S.sync_error})
            if path == "/api/model":
                return self.send(200, S.model_json, "application/json")
            if path == "/api/cad":  # the 3D model, only files the model lists
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                rel_ = (q.get("file") or [""])[0]
                if rel_ not in docmodel.find_cad(S.root):
                    return self.send(404, {"error": "not found"})
                with open(os.path.join(S.root, rel_), "rb") as fh:
                    return self.send(200, fh.read(), "model/gltf-binary")
            if path.startswith("/media/"):
                rel_ = urllib.parse.unquote(path[len("/media/"):])
                base = os.path.realpath(os.path.join(S.root, "docs", "media"))
                full = os.path.realpath(os.path.join(base, rel_))
                if not full.startswith(base + os.sep) or not os.path.isfile(full):
                    return self.send(404, {"error": "not found"})
                with open(full, "rb") as fh:
                    return self.send(200, fh.read(), mimetypes.guess_type(full)[0] or "application/octet-stream")
            return self.send(404, {"error": "not found"})

        def do_POST(self):
            # a custom header forces browsers to ask first (CORS preflight), which this
            # server never answers, so other web pages cannot post here.
            if self.headers.get("X-Doc") != "1":
                return self.send(403, {"error": "missing X-Doc header"})
            path = urllib.parse.urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            if n > 200 * 1024 * 1024:
                return self.send(413, {"error": "file too large (200 MB max)"})
            raw = self.rfile.read(n)
            try:
                who = (urllib.parse.unquote(self.headers.get("Tailscale-User-Name") or ""), self.headers.get("Tailscale-User-Login") or "")
                S.who = who if who[1] else None
                if path == "/api/bom.xlsx":
                    data = xlsx(json.loads(raw or b"[]"))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if path == "/api/pdf":
                    data = html_pdf(json.loads(raw or b"{}").get("html", ""))
                    if not data:
                        return self.send(501, {"error": "no Chrome, Chromium or Edge found to make the PDF"})
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
                if path == "/api/pick_folder":
                    return self.send(200, {"path": pick_folder()})
                if path == "/api/upload":
                    return self.send(200, S.upload(urllib.parse.unquote(self.headers.get("X-Filename", "upload")), raw,
                                                   urllib.parse.unquote(self.headers.get("X-Folder", ""))))
                m = re.match(r"^/api/stock/(\w+)$", path)
                if m:
                    msg = docstock.apply(S.root, m.group(1), json.loads(raw or b"{}"))
                    return self.send(200, {"message": msg[0].upper() + msg[1:], "stock": docstock.data(S.root)})
                m = re.match(r"^/api/(preview|apply)/(\w+)$", path)
                if not m:
                    return self.send(404, {"error": "not found"})
                return self.send(200, S.apply(m.group(2), json.loads(raw or b"{}"), dry=m.group(1) == "preview", who=S.who))
            except (doc.OpError, docedit.EditError, docmodel.ModelError, docstock.StockError) as e:
                return self.send(400, {"error": str(e)})
            except Exception as e:
                return self.send(500, {"error": f"{type(e).__name__}: {e}"})
    return H


BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]


ISSUE_EVERY = 30  # seconds between GitHub issue refreshes (about 360 API calls an hour)


def pick_folder():
    """The system's own folder dialog (Finder, Explorer, zenity), on the computer running keel serve."""
    if sys.platform == "darwin":
        cmd = ["osascript", "-e", 'POSIX path of (choose folder with prompt "Folder for library parts")']
    elif os.name == "nt":
        cmd = ["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
               "$d.Description = 'Folder for library parts'; if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }"]
    elif shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--directory", "--title=Folder for library parts"]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--getexistingdirectory", os.path.expanduser("~")]
    else:
        raise doc.OpError("No folder dialog on this computer: type the folder instead")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise doc.OpError(f"folder dialog failed: {e}")
    p = r.stdout.strip().rstrip("/\\") if r.returncode == 0 else ""
    home = os.path.expanduser("~")
    return ("~" + p[len(home):]) if p.startswith(home + os.sep) else p


def pdf_browser():
    for b in [os.environ.get("DOC_PDF_BROWSER")] + BROWSERS:
        if b and (shutil.which(b) or os.path.isfile(b)):
            return shutil.which(b) or b
    return None


def html_pdf(html):
    """Prints an HTML page to PDF with a headless Chrome/Chromium/Edge. None when there is no such browser."""
    b = pdf_browser()
    if not b:
        return None
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "page.html"), os.path.join(d, "page.pdf")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(html)
        subprocess.run([b, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer", "--hide-scrollbars",
                        f"--user-data-dir={os.path.join(d, 'profile')}", f"--print-to-pdf={out}", "file://" + src],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        return open(out, "rb").read() if os.path.exists(out) else None


def _page_code():
    """Changes when SysKeel's own page changes, not when the project does."""
    try:
        st = os.stat(os.path.join(os.path.dirname(os.path.abspath(__file__)), "docmodel_page.html"))
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return ""


def _own_code():
    here = os.path.dirname(os.path.abspath(__file__))
    out = {}
    for f in sorted(os.listdir(here)):
        if f.endswith(".py"):
            try:
                st = os.stat(os.path.join(here, f))
                out[os.path.join(here, f)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return out


def _restart_when_updated(S):
    """SysKeel's own files changed (an update): the same command starts again, so the page and the server never differ."""
    was = last = _own_code()
    while True:
        time.sleep(1)
        now = _own_code()
        if now == was or now != last:  # nothing new, or still being written
            last = now
            continue
        try:
            for p in now:
                with open(p, encoding="utf-8") as fh:
                    compile(fh.read(), p, "exec")
        except (SyntaxError, ValueError, OSError) as e:
            S.note(f"SysKeel was updated, but {e}: still running the old one")
            was = now
            continue
        with S.lock, docstock._lock:  # no edit half done
            docstock.flush()
            S.note("SysKeel was updated: starting again")
            sys.stdout.flush()
            args = list(getattr(sys, "orig_argv", [sys.executable] + sys.argv))[1:]
            os.execv(sys.executable, [sys.executable] + args + ([] if "--no-open" in args else ["--no-open"]))


def _who_has(port):
    """What answers on a taken port: the folder a keel serve works on, "" for another program, None when nothing answers."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/version", timeout=3) as r:
            d = json.loads(r.read())
        return d.get("root") or "" if isinstance(d, dict) else ""
    except (ValueError, urllib.error.HTTPError):
        return ""
    except OSError:
        return None


def _bind(root, port, handler, fixed, open_browser=False):
    """The server on a free port. None when this project is served already: a second one would only get in the way."""
    for n in range(port, port + (1 if fixed else 20)):
        try:
            return ThreadingHTTPServer(("127.0.0.1", n), handler)
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
        who = _who_has(n)
        if who and os.path.realpath(who) == os.path.realpath(root):
            print(f"\n  keel serve is already running for this project: http://127.0.0.1:{n}/")
            print("  Use that one. To stop it, press Ctrl+C in the Terminal tab it runs in, or run:")
            print(f"  kill $(lsof -ti tcp:{n} -sTCP:LISTEN)\n", flush=True)
            if open_browser:
                import webbrowser
                webbrowser.open(f"http://127.0.0.1:{n}/")
            return None
        if who is None:
            print(f"  port {n}: something holds it but does not answer, often a keel serve paused with Ctrl+Z. To end it:")
            print(f"  kill -9 $(lsof -ti tcp:{n} -sTCP:LISTEN)", flush=True)
        else:
            print(f"  port {n} is taken by {'keel serve for ' + os.path.basename(who) if who else 'another program'}", flush=True)
    raise SystemExit(f"keel serve: port {port} is taken. Pick another one with --port" if fixed else "keel serve: no free port found")


def serve(root, port=8765, push=True, interval=60, open_browser=True, follow=True, fixed=False):
    S = Server(root, push=push, interval=interval)
    httpd = _bind(root, port, make_handler(S), fixed, open_browser)
    if httpd is None:
        return
    port = httpd.server_address[1]
    print(f"keel serve: building the model for {root}", flush=True)
    S.rebuild(force=True, issues=False)  # GitHub is asked in the background, so the page opens at once
    threading.Thread(target=S.loop, daemon=True).start()
    if follow and os.name == "posix":
        threading.Thread(target=_restart_when_updated, args=(S,), daemon=True).start()
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    print(f"\n  open       http://127.0.0.1:{port}/")
    print(f"  share      tailscale serve --bg {port}   (your devices only)")
    print(f"  pushes     {'on' if push else 'off (--no-push)'} · checks GitHub every {interval} s · Ctrl+C stops\n", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
