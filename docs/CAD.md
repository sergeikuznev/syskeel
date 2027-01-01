# The 3D view: setup guide

The **3D** tab shows your CAD assembly in the page. Each component can be
clicked: if it is a part of the model, its panel opens (kind, subsystem,
part number, price, ports, wires, requirements).

You need three things:

1. A `.glb` export of the assembly, somewhere in the repo.
2. Component names that match your parts, or ties made in the page.
3. Optionally, a SolidWorks macro that rewrites the `.glb` every time you save,
   so the page is never out of date.

---

## 1. Export the assembly as .glb

### SolidWorks

File › Save As › **Extended Reality (\*.glb)**.

- **Do not tick Draco compression.** The page cannot read Draco-compressed
  files.
- **Suppress screws, nuts and other small hardware first.** They make the file
  big and add hundreds of clickable bits nobody needs.
- Save it inside the repo, e.g. `hardware/cad/rover.glb`. Any folder works
  except `.git`, `tools`, `build`, `node_modules` and folders starting with a
  dot.

### Other CAD

Any `.glb` (binary glTF) export works: Fusion, Onshape, FreeCAD, Blender.

Reload the page: the **3D** tab appears in VIEWS. With several `.glb` files
in the repo, the view has a picker.
The background buttons are remembered in the browser: Dark, Grey and Light for work (grey or
light when the model is dark), and Moon and Mars, outside or in a cave, by day and by night, for a picture
([more](PAGE.md#3d)). **Save picture** writes a PNG.

---

## 2. Link components to parts

Click a component in the 3D view.

- **Named like a part:** it opens that part's panel. Matching ignores case,
  spaces, punctuation and the SolidWorks instance number, so the component
  `Motor A-1` matches the part `motor_a`, and `TB6612FNG<1>` matches
  `tb6612fng`.
- **Anything else** shows as *structure* (frames, brackets). Its panel has
  **Tie to part**, which opens a window to choose the part: use it when a
  component is a part under another name. The tie is saved on the part as `attribute cad = "…";`.
  Clicking a tied component opens the part; its panel's **In 3D** section has
  **Change part** and **Untie**.

Ties hold across re-exports as long as the component keeps its name in CAD.

**Easiest habit:** name the SolidWorks component the same as the part in
SysKeel (`base_mcu`, `motor_a`, `lidar`), and nothing needs tying.

---

## 3. Optional: export on every save (SolidWorks macro)

The macro in the SysKeel repo, [`cad/solidworks/`](https://github.com/sergeikuznev/syskeel/tree/main/cad/solidworks) (`GlbOnSave.bas` and `GlbWatcher.cls`), writes the `.glb` each
time you save the assembly (Ctrl+S, or Cmd+S in Parallels), so the page always
shows the latest model.

### Install the macro (once)

1. In SolidWorks: Tools › Macro › **New**, save it as `GlbOnSave.swp` in a
   folder of your choice. The VBA editor opens.
2. In the editor: File › **Import File** › `GlbOnSave.bas`, then again for
   `GlbWatcher.cls`. Delete the empty module the editor created.
3. Tools › **References**: *SldWorks Type Library* must be ticked (it usually
   is).
4. Ctrl+S in the editor, then close it.

### Tell each assembly where its .glb goes (once per assembly)

File › Properties › **Custom** tab (not *Configuration Specific*), add a row:

| Property Name | Type | Value |
|---|---|---|
| `GLB folder` | Text | the folder in the repo, e.g. `\\Mac\Home\Documents\Projects\rover\hardware\cad` |

The file is named after the assembly (`Rover.SLDASM` → `Rover.glb`).
Assemblies without this property are never exported, so the macro is safe to
leave running for other work.

### Run it

Tools › Macro › **Run** › `GlbOnSave.swp`, once per SolidWorks session. The
status bar at the bottom shows **GLB export on**; after each save it shows
**GLB saved hh:mm:ss**.

To make this one click: right-click the toolbar › Customize › Commands ›
**Macro**, drag *New Macro Button* onto a toolbar and pick `GlbOnSave.swp`.

### SolidWorks on Windows in Parallels, repo on the Mac

Turn on Parallels › Configure › Options › Sharing › **Share Mac folders with
Windows**. Your Mac home folder appears in Windows as `\\Mac\Home`, so the
`GLB folder` property can point straight into the repo on the Mac. Save in
SolidWorks, refresh the browser on the Mac.

---

## Troubleshooting

| What you see | Why | Fix |
|---|---|---|
| No 3D tab | No `.glb` in the repo, or it is in a skipped folder | Move it, e.g. to `hardware/cad/` |
| "The 3D library did not load" | The project's copy of SysKeel is older than the 3D view | `keel init` in the project |
| The model does not load | Draco compression, or not a binary `.glb` | Export again without Draco |
| Saving does not update the model | The macro is not running, or the assembly has no `GLB folder` | Check the status bar for *GLB export on*; check the Custom property |
| "GLB export: folder not found" | The `GLB folder` path is wrong or the share is off | Fix the path; check Parallels sharing |
| A component opens nothing | Its name does not match a part | Rename it in CAD, or **Tie to part** |
| Every save takes a few seconds longer | The export runs on each save | Suppress small hardware to shrink the model |

The static `system.html` carries the model inside it (up to 40 MB), so it still
opens without the server.

## Moving parts

A `.glb` holds geometry only: SolidWorks mates are not exported, so an arm or
a steering axle stays where it was when you saved. Joint movement would need a
URDF export (the SolidWorks to URDF Exporter add-in), which the 3D view does
not read yet.
