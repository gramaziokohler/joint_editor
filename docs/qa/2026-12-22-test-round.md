# Test round, 2026-12-22

A manual round on `main` at `2df6627`: ten scenarios covering No-code, Expert,
switching between them, and Fixtures from Grasshopper, clicked through in a
real VS Code. What was found is below, most important first.

## Setup

- The `.vsix` built from HEAD (`npx vsce package`), installed with
  `ms-python.python` into a fresh, isolated VS Code for the web
  (`code serve-web --port 8766 --server-data-dir <scratch>`), driven from
  Chrome. The issues were retried afterwards in the desktop app: see
  [Desktop retest](#desktop-retest).
- The Managed Environment built from scratch from the vendored wheels.
- `jointEditor.logFile` set in the workspace settings, to follow both halves
  of the loop.
- Rhino 8 / Grasshopper with [grasshopper/joint_editor.gh](../../grasshopper/joint_editor.gh)
  copied next to the joints, as the README says.

## Scenarios

| # | Scenario | Result |
|---|---|---|
| 1 | New Joint from Catalogue, T butt, No-code with `expertMode` off | Pass. 2 steps, Fixtures 5/5, code generated, no mode switch shown |
| 2 | Edit it in No-code: change Keep, undo, click a beam then **+** Drilling, add a Length parameter and use it in a field, drag its slider, Suppress, Delete | Pass. Module and `.fixture.json` follow each edit. Issues [2](#2-picking-in-the-view-sometimes-hits-nothing), [8](#8-a-parameter-slider-is-useless-for-a-default-of-zero), [minor](#minor) |
| 3 | No-code → Expert, change a number in the code → No-code | Pass. `hole_dia=20` → `25` came back into the parameter and the docstring. Issue [7](#7-turning-on-expertmode-shows-no-switch-until-something-else-happens) |
| 4 | Expert, add a line no step can hold → No-code | Pass. *Keep my code*, *Drop my changes* and Undo in the editor all do what the banner says |
| 5 | Empty T joint from scratch: Tenon & mortise, then a Fixture made in the editor (duplicate, angle 75, slope 15, other sections) | Pass. Saved to the `.fixture.json`; the joint failing on it is explained in the popover. Issue [5](#5-typing-quickly-through-the-fixture-fields-loses-a-value) |
| 6 | New Joint from Starter: Expert only, Knob, parameter slider, Probe, a name already taken | Pass. Issue [8](#8-a-parameter-slider-is-useless-for-a-default-of-zero) |
| 7 | Grasshopper: the shipped L corner exported onto an Empty T joint, and onto a catalogue L butt, then loaded back | L butt round trip passes: the Model has 1 joint and 0 errors, and *Joint from Module* reloads on every save. Empty T: issues [3](#3-a-t-joint-shows-green-on-an-l-fixture-and-grasshopper-refuses-it), [4](#4-a-fixture-written-by-grasshopper-is-not-noticed) |
| 8 | Trials: run, open a cell, Back, change the code | Pass for running, drawing a cell and Back (72/72). Issue [6](#6-trial-results-do-not-go-stale) |
| 9 | Syntax and runtime errors; switching joints while a trial is drawn | Switching passes: the other joint is drawn on its own Fixtures. Issue [1](#1-a-file-left-broken-never-ghosts) |
| 10 | Reload Window; a taken name; `expertMode` off on a hand-edited joint | Pass. State comes back (the timeline's undo history does not); the switch stays as the way back; a taken name is never overwritten |

## Issues

### 1. A file left broken never ghosts

- [x] **Fixed.** A Run the fuse withholds now sets a timer for when the fuse
  runs out. When it fires, the buffer as it is then runs again and ghosts
  (`Bridge._ghost_later` in server.py; test
  `test_a_module_left_broken_ghosts_once_the_fuse_is_out_without_another_run`).

Type a syntax error and stop typing. The Fixtures go red (0/5), but the beams
stay as they were and the status keeps saying *2 beams live*. Seen twice.

The fuse is only looked at when a Run happens
([loop.py `decide_push`](../../src/joint_editor/loop.py), called from
`_run` in [server.py](../../src/joint_editor/server.py)). The Run that
starts the streak is withheld (`pushed=False` in the log), and if no Run comes
after the fuse expires, nothing ever pushes the ghost. ADR-0004 asks for
ghosting after 1 s of continuous failure, without another keystroke.

### 2. Picking in the view sometimes hits nothing

- [x] **Not reproducible.** It does not happen in the desktop app, and no cause
  was found by reading the code: `pointerRay` and the render both follow the
  canvas, the viewer never changes a mesh in place, and its materials are
  double-sided. Reopen it if it is seen again in VS Code for the web.

With a reference field being picked (*Along* on a Drilling, *Cut with* on a
Cut), hovering or clicking cross_beam gave *nothing there can go in that
field*. A log line in `_point_at` showed the webview sending `hits: []` while
the cursor was on the beam. Parts of the beam returned hits and others did
not. Picking a point on main_beam worked in the same session. Once, a plain
click on a beam (to select it for **+**) also missed, and a second click a few
pixels away worked.

It came after hiding the sidebar (which resizes the viewport) and after
selecting a beam with its move gizmo. Later the same joint picked fine, so the
trigger is not isolated. `pointerRay` and the server's `pick` both look right:
run directly on the same design and Fixture, `pick` resolves every side.
It does not reproduce in the desktop app: see
[Desktop retest](#desktop-retest).

### 3. A T joint shows green on an L Fixture, and Grasshopper refuses it

- [x] **Fixed** (the editor side). A Fixture whose two beams meet in a
  topology other than the joint class's `SUPPORTED_TOPOLOGY` now shows red in
  the strip and in Trials: *The beams meet in L, not T: a Model refuses this
  joint here* (`_topology_problem` in run.py). Beams that do not meet at all
  are let through. The missing empty L in the catalogue is still open.

The README's GH file ships an L corner. Exported onto an Empty T joint, the
Own Fixture's dot is green and the joint draws. In Grasshopper the Model then
refuses it: *The cluster topology must be: TOPO_T for GhScratchJoint*. The
only warning in the editor, *The beams meet in L, not T: move them*, is on the
Joint tab. The Fixture strip says nothing.

Related: there is no empty L in the catalogue, so a joint from scratch for the
shipped L design has to start as T and change topology on the Joint tab.

### 4. A Fixture written by Grasshopper is not noticed

- [x] **Fixed** (needs a check in the real app). The extension watches
  `*.json` files and reruns a joint when its Fixture file is written on disk,
  if the joint is open in an editor. This replaces the old save hook, so a
  Fixture saved in VS Code for a joint that is not open no longer runs it.
  The bridge draws on an Own Fixture that has just turned up for a module
  (`_own_seen` in server.py).

After *export* writes `<name>.fixture.json`, the viewport keeps showing the
stock Fixtures. *Own* appears only after something re-runs the module
(switching tabs). Even then the view stays on the stock Fixture it was on,
not on the Own one the README says is tried first.

### 5. Typing quickly through the Fixture fields loses a value

- [x] **Fixed.** A field's change was built on the beams of the last Run,
  which the Run after the previous field's write had not yet refreshed, so it
  wrote the earlier field's value back. It is now built on the beams in the
  file (`_change_fixture` in server.py). A field just left may still show its
  old value until that Run arrives.

In a duplicated Fixture: type the slope, Tab, type the width, Tab, type the
height, Tab. The width (80) reverted to 60, in the view and in the file.
Typed on its own with a pause, it saved. The refresh from one field's commit
seems to overwrite the next field while it is being typed in.

### 6. Trial results do not go stale

- [x] **Fixed.** Trials remember the code they ran on. A Run of other code
  (an edit, a dragged value, a syntax error) marks finished or stopped results
  stale, and the grid says *The code changed since they ran: run them again.*

After a run, change the code (a real change, e.g. `setback` default
`0.0` → `5.0`), or even break it with a syntax error. The grid still says
*72/72 ran*, all green. The README says a code change stops the trials. A run
in progress may stop, but the results left on screen look current.

### 7. Turning on `expertMode` shows no switch until something else happens

- [x] **Fixed** (needs a check in the real app). `rerunActive()` falls back
  to the Joint Module the last Run was of when the active editor is not one:
  the viewport focused, or `settings.json` open to change the setting. The
  other callers (environment settings, Rebuild, Retry) gain it too.

With the viewport focused, set `jointEditor.expertMode` to `true`. No
No-code / Expert switch appears, and the log shows no Run. It appears at the
next timeline update (e.g. picking another Fixture). The setting handler calls
`rerunActive()`, which does nothing when there is no active text editor
([extension.ts](../../extension/src/extension.ts), `rerunActive`).

### 8. A parameter slider is useless for a default of zero

- [x] **Fixed: the No-code rescale.** The slider's range was worked out from
  each value, so it grew under the pointer as a drag's values came back. It
  is now held still, and grows only when the value leaves it or is released
  at its top end (`ParameterSlider.vue`).
- [x] **Fixed: held at the top end.** It grew at each Run while the pointer
  was still down, since `dragging` goes back to `null` whenever Python catches
  up. The range is now also held while the pointer is down on the slider. In
  the desktop app: held at 50 for 4 s, 0..50 stays; it grows to 0..100 on release.
- [x] **Fixed: a zero default.** A joint parameter at zero, in the Panel and
  in Trials, is moved on the Fixture's largest beam section: the Starter's
  `setback` on 60 × 120 beams gets −120..120, and Trials try it at 120. Knobs
  on code literals keep ±1.

The Starter's `setback` (a length in mm, default 0) gets a slider of about
0–1 mm, and Trials test it at 0.45 and 1.35. Half and one and a half times
zero gives nothing useful. A Length parameter added in No-code also rescales
its range after a drag: dragging 10 → 20 changed the range from 0–20 to 0–40.

### 9. A new joint can open over the viewport

- [x] **Fixed** (did not reproduce on desktop; not retried on the web). The
  new file was moved off the viewport only once its first Run came back
  (`runIfJointModule`), which on a slow first Run is late or racy. **New
  Joint** now moves it out of the viewport's group as soon as it opens.

If the viewport's editor group has focus when **New Joint from Catalogue**
runs, the new `.py` opens in that group and covers the viewport.

### Minor

- The selected step's reference-face marking z-fights with the beam face
  (striped yellow on the top of cross_beam while a Drilling is selected).
- Selecting a beam adds its chip under **+**, which moves **+** sideways, so
  the first click on **+** misses.
- The Fixture popover stays open, even across joints, until Trials is opened.
- Clicking the step that is already selected does not bring back the Step tab
  when the Parameters tab is showing.
- The parameter kind dropdown is cut off ("Lengtl").
- For a name already taken, VS Code first asks *Are you sure you want to
  overwrite it?*, then the extension says it never replaces a joint. The first
  question is misleading.
- The first **New Joint from Catalogue** waits about 10 s for the environment
  before its picker appears, with only a toast to say so.
- Editing Angle on a Fixture exported from Grasshopper rewrites its beams in
  place, without saying they no longer match the design. The next export
  silently replaces them again.
- *Joint from Module* importing the module writes a `__pycache__` folder into
  the joints folder.
- During a syntax error the stock Fixtures disappear from the strip (it shows
  *Own* only, 0/1), since the topology cannot be read.
- After Reload Window the timeline's undo history is empty.

## Desktop retest

The same issues, retried in the desktop app (VS Code 1.150, macOS) with a
`.vsix` built from `2df6627`, in a fresh, isolated profile, driven over the
Chrome DevTools Protocol. 7 of the 9 issues reproduce. Issues 2 and 9 do not.

Ways this run differs from the web round:

- `files.simpleDialog.enable` was on, so the save dialog is VS Code's own,
  the one the web build always uses. The native macOS dialog was not tried.
  This matters for issue 9 and the taken-name prompt.
- Mouse and keys were synthetic (CDP), not a real trackpad.
- `extension/joint-editor-0.1.0.vsix` in the repository is stale: it was
  built from `cb43f51`, before `expertMode`, and shows the mode switch with
  the setting off. Build from HEAD before testing.

| Issue | Desktop | Seen |
|---|---|---|
| [1](#1-a-file-left-broken-never-ghosts) | Reproduces | 0/5, beams stay, *2 beams live*, `pushed=False` and no Run after it |
| [2](#2-picking-in-the-view-sometimes-hits-nothing) | **Does not reproduce** | 0 misses in 297 hovers over cross_beam, picking *Cut with* and a new Drilling's *Along*. Also tried after hiding and showing the sidebar, after a real resize, and with main_beam selected by its gizmo |
| [3](#3-a-t-joint-shows-green-on-an-l-fixture-and-grasshopper-refuses-it) | Reproduces (editor side) | Own, an L, is green on an Empty T joint. The only warning is on the Joint tab. The Grasshopper side was not retried |
| [4](#4-a-fixture-written-by-grasshopper-is-not-noticed) | Reproduces | `beams` written into the file from outside: no Run. *Own* appears after a tab switch, and the view stays on stock 90° |
| [5](#5-typing-quickly-through-the-fixture-fields-loses-a-value) | Reproduces, worse | Typed 15 → 80 → 140 and got 5 → 60 → 40, on screen and in the file. At about 150 ms a key, the width (90 → 60) and the height (150 → 50) were still lost. One field typed alone saves |
| [6](#6-trial-results-do-not-go-stale) | Reproduces | After a syntax error: Fixtures 0/5, grid still *23/23 ran*, all green |
| [7](#7-turning-on-expertmode-shows-no-switch-until-something-else-happens) | Reproduces | `expertMode` turned on with the viewport focused: no switch, no Run. The switch appears after picking another Fixture |
| [8](#8-a-parameter-slider-is-useless-for-a-default-of-zero) | Reproduces | The zero range comes from `_derived_range` in [knobs.py](../../src/joint_editor/knobs.py), so it is the same on every client. The rescale also reproduces: dragging a new Length to 22 changed 0–20 to 0–44 |
| [9](#9-a-new-joint-can-open-over-the-viewport) | **Does not reproduce** | The viewport's group was active, and the new `.py` still opened in the code group |

Minor items:

- Reproduce:
  - Selecting a beam adds its chip and moves **+**.
  - The Fixture popover stays open across joints.
  - Clicking the step that is already selected stays on Parameters.
  - During a syntax error the strip shows *Own* only, 0/1.
  - The timeline's undo history is empty after Reload Window.
  - The first **New Joint from Catalogue** waited about 22 s on a new
    environment, with only a toast.
- Do not reproduce: the kind dropdown shows "Length" in full.
- Not retried:
  - the z-fighting
  - the taken-name prompt (the native macOS save dialog asks its own
    "replace?" too)
  - Angle on a Grasshopper Fixture
  - `__pycache__` (from Grasshopper)

## Desktop retest after the fixes

The same way as above, with a `.vsix` built from `5f15f69`, in a new
isolated profile and a new Managed Environment, `expertMode` off to start.
`pytest`: 490 passed.

| Issue | After the fixes | Seen |
|---|---|---|
| [1](#1-a-file-left-broken-never-ghosts) | Fixed | 1 s after the last key, a Run nobody asked for pushes (`pushed=True`); the beams ghost and the status says *2 stale* |
| [3](#3-a-t-joint-shows-green-on-an-l-fixture-and-grasshopper-refuses-it) | Fixed | An L written as Own: red, 5/6, *The beams meet in L, not T: a Model refuses this joint here*; Trials say the same (23/24) |
| [4](#4-a-fixture-written-by-grasshopper-is-not-noticed) | Fixed | `beams` written from outside: a Run within 1 s, *Own* appears and is drawn |
| [5](#5-typing-quickly-through-the-fixture-fields-loses-a-value) | Fixed | Slope, both widths and heights, typed at full speed and at 150 ms a key: every value stays, on screen and in the file |
| [6](#6-trial-results-do-not-go-stale) | Fixed | After a syntax error: *The code changed since they ran: run them again.* |
| [7](#7-turning-on-expertmode-shows-no-switch-until-something-else-happens) | Fixed | With the viewport focused, and with `settings.json` the active editor: the switch comes and goes at once |
| [8](#8-a-parameter-slider-is-useless-for-a-default-of-zero) | Fixed, one gap left (since fixed) | Starter `setback`: −120..120, Trials at 120. A No-code Length holds 0..20 through a drag inside it, **but** held at its top end it doubles at each Run while the pointer is still down: 20 → 1280 in 3 s, and 1280 is written. `dragging` goes back to `null` whenever Python catches up, not on release. The Panel's slider holds −120..120 until release |
| [9](#9-a-new-joint-can-open-over-the-viewport) | Fixed | With the viewport's group active, the Starter's new `.py` opened in the code group |

No regressions found in scenarios 1, 3, 4 and 10. Minor items:

- Fixed by the way: during a syntax error the strip keeps the stock Fixtures (0/5), not *Own* alone.
- Still there: the Fixture popover stays open across joints; the first
  **New Joint from Catalogue** waited about 38 s on a new environment.
- `Cmd+A` in a Fixture field, then typing within about 150 ms, loses the first
  character: VS Code sends the select-all back to the webview late. It may have
  added to what issue 5's desktop row reported.
- Trials stay stale after an edit is undone back to the code they ran on.

## Not covered

- **The native save dialog in the desktop app.** See
  [Desktop retest](#desktop-retest).
- **Whether the joints are right.** Green means a joint ran; whether the tenon
  and drilling geometry is correct was not checked.
- **The Topology dropdown.** Native dropdowns inside the webview could not be
  driven from the test browser, so changing a joint's topology was not tried.

## Marketplace 0.2.1 on a clean VS Code

The ten scenarios again, with **Joint Editor 0.2.1 installed from the
Marketplace** (`code --install-extension gramaziokohler.joint-editor`, which
pulled in `ms-python.python` 2026.14, Pylance and Python Environments 1.46),
in VS Code 1.150 on macOS with a new, isolated profile and extensions folder.
uv's cache and Python installs were also new, so nothing came from earlier
rounds. Driven over CDP as before; Rhino 8 / Grasshopper for scenario 7.
`expertMode` off to start.

Following the install page: trust the folder, then **Install Python
Environment**. It fetched uv, Python 3.13 and `compas_timber` 3.0.2 in about
64 s, with a toast at each stage. After that, the first **New Joint from
Catalogue** showed its picker in 2.4 s.

| # | Scenario | Result |
|---|---|---|
| 1 | New Joint from Catalogue, T butt, `expertMode` off | Pass. 2 steps, Fixtures 5/5, no mode switch. Imports flagged: see [A](#a-pylance-never-gets-the-managed-environment) |
| 2 | No-code: Keep, undo, click a beam then **+** Drilling, Length parameter used as the diameter, drag, Suppress, Delete | Pass. Module and `.fixture.json` follow each edit (the module through its editor buffer). The beam click hit first time |
| 3 | No-code → Expert, `hole_dia=20` → `25` → No-code | Pass. Back in the parameter and the docstring |
| 4 | Expert, a line no step can hold → No-code | Pass. *Keep my code*, *Drop my changes* and editor Undo do what the banner says |
| 5 | Empty T, Tenon & mortise, a Fixture made in the editor | Pass. Angle 75, slope 15, 80 × 140, 70 × 160 typed through with Tab: all kept, on screen and in the file. The joint failing on it is explained in the popover |
| 6 | New Joint from Starter: taken name, Knob, `setback`, Probe | Pass. A taken name gets the native *already a joint… Pick Another Name* and is never overwritten. Knob `self.taper = 4.0` drags (0..8) and rewrites the literal. `setback` −120..120. Probe on `face = …` draws the frame |
| 7 | Grasshopper: the L corner exported onto the Empty T, and onto a catalogue L butt | Pass. Empty T: *Own* appears within a second, red, *The beams meet in L, not T: a Model refuses this joint here*, and Grasshopper's Model refuses it too. L butt: Model with 1 joint, 0 errors; a save in VS Code reloads *Joint from Module*. See [B](#b-the-grasshopper-workflow-is-not-documented-for-marketplace-users) |
| 8 | Trials: run, open a cell, Back, change the code | Pass. 23/23, *Drawing Rolled 45°*, Back, then *The code changed since they ran: run them again.* |
| 9 | Syntax and runtime errors; switching joints with a trial drawn | Pass. A syntax error is withheld (`pushed=False`), then ghosts 1 s later with no keystroke (*2 stale*, strip keeps the stock Fixtures at 0/5). `1 / 0` squiggles and ghosts. The Starter, switched to, draws on its own Fixture |
| 10 | `expertMode` off on a hand-edited joint; Reload Window | Pass. The hand-edited joint keeps its switch; a No-code one loses it. Tabs, viewport and Fixture come back after Reload |

Issues 1 and 3 to 9 above hold in the published build. Issue 2 (picking) was
not seen: every beam click hit.

### A. Pylance never gets the Managed Environment

- [x] **Fixed.** The Environments extension is taken to own the selection only
  where the Python extension hands it over: installed and
  `python.useEnvironmentsExtension` on (`environmentsOwnSelection` in
  interpreter.ts). Otherwise the selection is made through the Python
  extension too, and checked there. The Environments extension is still told,
  since its status bar item shows the interpreter either way. Checked with a
  `.vsix` in two new profiles, with the setting off (the default) and on: in
  both, Pylance's `pythonPath` is the Managed Environment, a new T butt has 0
  problems, and the status bar shows *joint-editor (3.13.12)*.

After **Install Python Environment** the toast says *Joint Editor selected its
Python environment, so that the imports in your joints resolve in the editor*,
and the status bar shows *joint-editor (3.13.12)*. But every `compas` and
`compas_timber` import is flagged *could not be resolved* (7 on a new T butt,
23 across four joints). The Python Language Server log shows Pylance still on
`/opt/homebrew/bin/python3`, and it stays there after Reload Window.

`selectInterpreter` in [interpreter.ts](../../extension/src/interpreter.ts)
calls the Python Environments extension's `setEnvironment` whenever that
extension is installed, and returns. With these versions the Python extension
still runs its own selection (its *Select Interpreter* picker is the old one,
and the Managed Environment is not listed there), and Pylance follows that one.
So the selection reaches the Environments extension's status item and nothing
else.

Workaround, and the check that this is the cause: *Python: Select
Interpreter → Enter interpreter path…* with the Managed Environment's
`bin/python`. Pylance switches at once and the 23 warnings go.

Every new user hits this: the first file they see is full of red imports.

### B. The Grasshopper workflow is not documented for Marketplace users

The README no longer mentions Grasshopper, the website has nothing on it, and
`joint_editor.gh` is not in the `.vsix`. Someone who installed from the
Marketplace has no way to find the file or the round trip. The panel inside
the `.gh` explains it well once you have the file.

### Minor

- New: in Restricted Mode none of the commands exist (the extension is not
  activated), and the install page does not say to trust the folder first.
- New: the wheel inside 0.2.1 is `joint_editor-0.1.0`. Harmless, but the
  versions do not match if someone compares them.
- Fixed since the first round: a beam's chip no longer moves **+**; the kind
  dropdown reads "Length"; the first **New Joint** no longer waits on the
  environment once it is installed.
- Still there:
  - the selected step's reference face z-fights with the beam's face
  - the Fixture popover stays open across joints
  - Trials stay stale after an undo back to the code they ran on
  - *Joint from Module* writes `__pycache__` into the joints folder
  - a parameter on a hand-edited No-code joint (`hole_dia`) is not tried by
    Trials: only an *as is* column. Not looked into
- Not retried: Angle on a Grasshopper Fixture, the topology dropdown, VS Code
  for the web, whether the geometry is right.
