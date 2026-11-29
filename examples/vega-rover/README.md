# VEGA-1: a finished doc-kit project

A made-up inspection rover with every part of doc-kit filled in: subsystems, wiring, power,
ROS 2 nodes, requirements with test evidence, faults, decisions, BOM, procedures, devlog and media.
Use it as a reference for what a project looks like once the documentation is complete.

Everything here is fictional: the robot, the team and the GitHub repo.

## Look at it

Open `docs/system.html` in a browser. It is the static snapshot of the page and needs nothing else.

## Run it

From this folder, with the doc-kit that contains it:

```
python3 ../../doc.py serve
```

Edits on the page are committed to the doc-kit repo, so to play with it, copy the folder out first:

```
cp -R examples/vega-rover ~/vega-rover && cd ~/vega-rover
mkdir -p tools && cp -R <path to doc-kit> tools/doc-kit
git init -b main && git add -A && git commit -qm "VEGA demo"
python3 tools/doc-kit/doc.py serve
```

The Issues tab stays empty: the issues in the published demo come from a GitHub repo that does not exist.
