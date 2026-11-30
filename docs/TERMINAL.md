# Using the terminal

SysKeel is used on the page ([PAGE.md](PAGE.md)). The terminal is only for
what the page cannot do for itself: installing SysKeel into a project, the git
hooks of your clone, starting the server, and checks in scripts and CI.

| Command | What it does |
|---|---|
| `python3 keel.py init <project>` | install or update SysKeel in a project (run from the SysKeel folder) |
| `keel install-hook` | install the commit check and the reminder hook in this clone |
| `keel serve` | start the page |
| `keel model` | rebuild the facts, check the wiring, write `docs/system.html` |
| `keel report` | write the static status page `docs/report.html` |
| `keel help`, `keel version` | |

**Contents**

1. [Installing SysKeel in a project](#1-installing-syskeel-in-a-project)
2. [The shortcut](#2-the-shortcut)
3. [Hooks](#3-hooks)
4. [The server](#4-the-server)
5. [Checks without the page](#5-checks-without-the-page)
6. [Scripts and CI](#6-scripts-and-ci)
7. [Updating SysKeel in a project](#7-updating-syskeel-in-a-project)
8. [What moved to the page](#8-what-moved-to-the-page)

---

## 1. Installing SysKeel in a project

```bash
git clone https://github.com/sergeikuznev/syskeel.git
python3 syskeel/keel.py init /path/to/your/project
```

It asks one thing: the **project name**, used in file names
(`docs/model/<name>_arch.sysml`), so letters, digits and `_` only. Pass
`--name ROVER_1` to skip the question. Everything else (subsystems, boards,
ROS2 folders) is added on the page under **Setup**: `init` fills in no defaults.

It creates, and never overwrites:

```
docs/README.md                how the docs work; its subsystem table is written by Setup
docs/requirements.md, fdir.md, devlog.md
docs/decisions/, procedures/, icd/, media/
docs/model/model.toml         project name; Setup adds subsystems, boards, ROS2 folders
.github/ISSUE_TEMPLATE/       Idea and Bug forms; Setup writes their subsystem list
tools/syskeel/                keel.py, docmodel.py, docserve.py, docedit.py, the page, vendor/elkjs, guides/
```

Commit what it created.

---

## 2. The shortcut

Add once per computer, to `~/.zshrc` or `~/.bashrc`:

```bash
alias keel='python3 "$(git rev-parse --show-toplevel)/tools/syskeel/keel.py"'
```

`keel` then works from any folder inside any project that has SysKeel.

---

## 3. Hooks

`keel install-hook` installs two git hooks in this clone. Hooks are not shared
through the repo, so each person who commits runs it once.

- **pre-commit**: regenerates `<name>_facts.sysml` from the `.ioc` files, the
  ROS2 code and the records, adds it to the commit, and stops the commit when
  the wiring no longer matches the facts:
  ```
  ✕ docs/model/ROVER_arch.sysml:102: connect CTRL.mcu.NRF24_CE to COMM.radio.ce:
    rover.CTRL.mcu has no port 'NRF24_CE' (it is not in the .ioc any more - pin renamed or removed?)

  Commit stopped. Fix the wiring on the page (keel serve, Electrical view), or commit anyway with: git commit --no-verify
  ```
- **post-commit**: after a commit whose message closes an issue (`fixes #12`),
  prints a reminder to record what came out of it (a decision, a test result, a procedure) on the page.

Commits made by the page skip the check, so a half-finished wiring change
is never blocked; problems show on the page instead.

---

## 4. The server

```bash
keel serve [--port 8765] [--interval 60] [--no-push] [--no-open] [--try]
```

- Serves the page at `http://127.0.0.1:8765` (this computer only) and opens it in your browser; `--no-open` skips that.
- `--try` serves a scratch copy instead (in the temp folder, made fresh each run, with its own git): edit freely,
  nothing in this folder changes and nothing is committed or pushed. The examples inside the SysKeel repo always run this way.
  Share it with your own devices with `tailscale serve --bg 8765`.
- Every `--interval` seconds: `git pull --ff-only`, and a rebuild when any input
  changed (the `.ioc` files, the ROS2 folders, `docs/`). GitHub issues refresh every 30 seconds.
- Each form writes files, commits them with a `doc: …` message and pushes
  (`--no-push`: commit only).
- It refuses to write a file that has uncommitted changes in this clone.
- PDFs (review pack, BOM) are made here with a headless Chrome, Chromium, Edge
  or Brave; set `DOC_PDF_BROWSER=/path/to/browser` to use another one.
- Ctrl+C stops it. It runs only while that terminal is open and the computer is awake.

Details and the long-term setup on a lab PC: [PAGE.md](PAGE.md#14-running-the-server-long-term).

---

## 5. Checks without the page

```bash
keel model                     # facts, check, docs/system.html, opens it
keel model --check             # facts and check only; exit 1 on a problem
keel model --no-open --no-issues
keel report [--no-open] [--no-issues]
```

`docs/system.html` is the page without forms, for reading offline.
`docs/report.html` is a one-page status summary (requirements, faults, decisions).

---

## 6. Scripts and CI

`keel model --check` exits 1 when the wiring is broken, which also catches
commits from people who did not install the hook. In GitHub Actions:

```yaml
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: python3 tools/syskeel/keel.py model --check
```

The records are plain Markdown tables, and the model is two small text files
(`docs/model/model.toml`, `docs/model/<name>_arch.sysml`), so scripts can read
them directly.

---

Per-computer settings (the part library folders and the default one) are in
`~/.config/syskeel/settings.json`.

---

## 7. Updating SysKeel in a project

```bash
cd path/to/SysKeel && git pull
python3 keel.py init path/to/your/project
cd path/to/your/project && keel install-hook
```

`init` replaces everything in `tools/syskeel/` and leaves your docs untouched. Restart
`keel serve` afterwards. Projects set up with 0.2 keep working: their
README subsystem table is taken over into `model.toml` on the first Setup
change, and an untouched 0.2 default list is cleared, so Setup starts empty.
Projects set up before 0.5 had its files loose in `tools/`: `init` moves
them into `tools/syskeel/` (your own files in `tools/` are left alone), updates
the hooks and the Pages workflow, and the shortcut must then point at
`tools/syskeel/keel.py`.

SysKeel was called **doc-kit** until 0.9. Running `init` on a doc-kit project moves
`tools/doc-kit/` to `tools/syskeel/`, points the hooks and the Pages workflow at
`keel.py`, and renames the README markers. Replace the old `doc` shortcut in
`~/.zshrc` with the `keel` one above; settings in `~/.config/doc-kit/` are picked up
automatically.

---

## 8. What moved to the page

Earlier versions asked questions in the terminal. Each of those is now a form
on the page, writing the same files:

| Was | Now |
|---|---|
| `doc` (menu), `doc idea`, `doc bug`, `doc decision`, `doc req`, `doc fault`, `doc procedure`, `doc check`, `doc log` | **+ New** |
| `doc test ID` | **Record test** on the requirement |
| `doc update ID` | **Edit**, **Mark deleted**, **Change status** on the record |
| `doc model setup` | **Setup**: subsystems, boards, ROS2 code folders |
| writing `<name>_arch.sysml` by hand | **+ Part** and wiring in Electrical and Power; ROS plans in Software |
| editing the subsystem lists in `docs/README.md` and the issue forms | **Setup → Subsystems** |
| `doc tidy` | not needed: requirements are always written into their subsystem's section |
