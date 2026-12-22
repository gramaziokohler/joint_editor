# Joint Editor

A VS Code extension for writing new `compas_timber` joints, with a live loop:
you edit the Python file, and the beam geometry it produces redraws in a
browser window as you type. No reinstalling, no restarting Grasshopper.

What comes out is ordinary source code — a Python module you can drop into an
installable package.

## The two files you work with

- **Joint Module** — `my_joint.py`, a normal Python file with one `Joint`
  subclass in it. This is the thing you're writing.
- **Fixture** — `my_joint.fixture.json`, sitting next to it. Plain data: the
  beams to test against, which beam plays which role (`main_beam`,
  `cross_beam`, …), and any other values the joint's `__init__` takes. There is
  no UI for it in v1 — you edit the JSON, and the extension gives you
  completion in it.

Every draw is one **Run**: the module plus the fixture in, geometry out.
Nothing is remembered between Runs, so a Run that crashes costs nothing.

## How it fits together

```
VS Code extension  ──stdio JSON──>  joint_editor.server  ──>  Worker process
   (TypeScript)                          (Python)              (runs the joint)
        │                                    │
   diagnostics                            pushes geometry
   in the editor                             │
                                             v
                                     browser viewport
                                     (compas_threejs)
```

- **Extension** ([extension/src/](extension/src/)) — deliberately thin. It
  watches your unsaved buffer, waits for you to stop typing (300 ms), sends the
  text over, and shows whatever errors come back as red squiggles. It decides
  nothing else.
- **Server** ([src/joint_editor/server.py](src/joint_editor/server.py)) — a
  long-lived Python process the extension talks to over its stdin/stdout, one
  JSON object per line. All the real decisions live here.
- **Worker** ([src/joint_editor/worker.py](src/joint_editor/worker.py)) — a
  separate OS process that actually runs your joint. It pays the slow geometry
  imports once, and since it holds no state, it can be killed and restarted at
  any time — which it is, so a hang or a segfault in your code is just a stale
  frame on screen, not a dead tool.
- **Viewport** ([src/joint_editor/viewport.py](src/joint_editor/viewport.py)) —
  pushes the resulting meshes to a `compas_threejs` window in the browser. If a
  Run produces no geometry for a beam, the last good one stays on screen,
  greyed out, so you can see it's out of date.
- **Panel** ([src/joint_editor/ui.py](src/joint_editor/ui.py)) — the tool's own
  UI drawn over the viewer's canvas, declared in Python and rendered by an
  overlay served from our own copy of the viewer page. It says whether the
  beams on screen are Live or Stale, and holds the Knob. See
  [The viewport's UI](#the-viewports-ui).
- **Knob** ([src/joint_editor/knobs.py](src/joint_editor/knobs.py)) — put the
  cursor on a number in your joint and a slider for it appears in the
  viewport; drag it and the number in your file changes as the beams move.
  See [Dragging a value](#dragging-a-value).
- **Probe** ([src/joint_editor/probes.py](src/joint_editor/probes.py)) — put
  the cursor on a variable holding a frame and that frame is drawn in the
  viewport; on one holding a number and the number is read out in the Panel.
  Nothing is added to your file. See [Looking at a value](#looking-at-a-value).
- **`debug` package** ([packages/joint-editor-debug/](packages/joint-editor-debug/))
  — `debug.show(geometry, "label")` from inside your joint draws that geometry
  in the viewport. Outside the tool the call does nothing, so the line can stay
  in the file you ship.

- **Timeline** ([src/joint_editor/timeline/](src/joint_editor/timeline/)) —
  for making a joint without writing it: steps with forms around the 3D view,
  which write the Python file. See [Starting on the timeline](#starting-on-the-timeline).

The reasoning behind each of these choices is written down in
[docs/adr/](docs/adr/). What's in and out of the first version is in
[docs/v1-scope.md](docs/v1-scope.md), and the vocabulary is in
[CONTEXT.md](CONTEXT.md).

## Install

You need Python 3.10+, [uv](https://docs.astral.sh/uv/), Node.js, and VS Code.

```bash
git clone <this repo>
cd joint_editor
uv sync                     # Python side, including the debug package
cd extension && npm install # TypeScript side; F5 compiles it for you later
```

Note that `compas_timber` is installed straight from git, not PyPI — see
[ADR-0009](docs/adr/0009-upstream-dependency-policy.md) for why.

## Quick start

A Starter ships with the tool, so there's nothing to write before you can see
the loop run. From the terminal:

```bash
uv run joint-editor new my_joint.py
uv run joint-editor run my_joint.py my_joint.fixture.json
```

`new` writes a T-butt joint as `my_joint.py`, with the class renamed to
`MyJoint`, and its Fixture `my_joint.fixture.json` beside it — the pair is
the unit, and it never overwrites either. `run` opens a browser window with
two beams: `main_beam` butted against the face of `cross_beam`.

In VS Code it's **Joint Editor: New Joint from Starter**: pick where the
module goes, and it opens with its first Run already on screen.

### Starting on the timeline

**Joint Editor: New Joint from Catalogue** asks for a joint to start from (a
butt, a lap, a tenon…) and where to put it. The joint opens with its steps
under the 3D view. Select one to change it, press **+** to add one, drag a
parameter's slider; the Python file beside it is written for you, and the
selected step's lines are marked in it. You can close the code's tab and work
in the view alone. To work on one beam, click it first: **+** then lists the
processings, and adds them to that beam.

This is **No-code** mode. **Expert**, next to it under the 3D view, brings up
the same joint's code to work on like any other Joint Module. Going back to
**No-code** takes along the numbers you changed. Anything else you wrote has no
step to go to, so you are asked whether to keep your code or drop your changes.
A joint written by hand only has **Expert**. The switch is off by default: turn
on `jointEditor.expertMode` in the settings to see it. Off, it still shows up
on a joint edited by hand, so you can bring it back to **No-code**.

The steps are kept in the `.fixture.json` beside the Python file, along with
any [Fixtures](#the-fixtures-under-the-view) of your own. Move, rename and
commit the two together: without the `.fixture.json` the joint still runs, but
only as code. A joint that still ends in `JOINT_DESIGN` opens as before, and its
steps move to the `.fixture.json` with your first edit on the timeline.
[ADR-0020](docs/adr/0020-the-timeline-is-a-file-that-generates-and-reads-back.md),
[ADR-0022](docs/adr/0022-no-code-and-expert-are-two-ways-into-one-file.md),
[ADR-0023](docs/adr/0023-a-timeline-s-beams-are-its-fixture-s.md) and
[ADR-0024](docs/adr/0024-a-timeline-is-kept-in-its-fixture-file.md) have the
details. From the terminal:

```bash
uv run joint-editor templates
uv run joint-editor new my_joint.py --timeline notched_t_butt
```

### The Fixtures under the view

Every joint, written by hand or not, is tried on a handful of beam situations:
90°, other angles, sloped, thin on thick. Each has a dot: green if the joint
runs on it, red if it fails (point at it to read why). Click one to see the
joint on it. To try beams of your own, duplicate one and type its angle, slope
and sections; it is saved in `my_joint.fixture.json`.

Dragging a beam in the view only moves it out of the way. The joint stays as it
is until you press *reset*.

### Trials

The flask beside the Fixtures opens **Trials**. *Run trials* runs the joint on
every Fixture and on about twenty more situations - sharper angles, slopes
either way, a slope and an angle together, a beam rolled about its axis, other
sections - with each parameter at its low and its high, one at a time. The low
and high are the parameter's min and max when the timeline gives it a range,
otherwise half and one and a half times its value. The grid fills in as they
run; a red cell says why when you point at it, and clicking a cell draws the
joint there until you pick a Fixture again or press *Back*. Change the code and
the trials stop: run them again. Green means it ran; whether it is a good joint
there is still yours to see.
[ADR-0025](docs/adr/0025-trials-run-the-joint-on-more-situations-at-each-parameters-ends.md)
has the details; the situations are the table in
[presets.py](src/joint_editor/presets.py).

### The live loop

To get the live loop instead, open **this repo's root folder** in VS Code and
press F5. A second window opens — the Extension Development Host — already
showing [examples/](examples/), with the extension loaded and the interpreter
pinned by [examples/.vscode/settings.json](examples/.vscode/settings.json).
Open [examples/starter_t_butt.py](examples/starter_t_butt.py) there.

The camera frames itself on the beams on the first Run and is yours after
that — Runs fire every 300 ms, so re-framing on each one would fight you
every time you moved the view.

Geometry is drawn scaled into the viewer's world (`VIEWER_SCALE` in
[viewport.py](src/joint_editor/viewport.py) — millimetres in, metres out).
`compas_threejs` hardcodes its camera's near and far planes at 0.1 and 1000
with no way to set them, and a Fixture-sized model in millimetres does not
fit between them at any field of view. Your Fixture, your Joint Module and
every `debug.show()` call stay in millimetres; only what crosses to the
viewer is scaled.

The beams appear as soon as the file opens, and the viewport opens in a tab
beside the code: a webview of the extension's own, fed by a WebSocket the
extension owns on a port the OS picks (ADR-0017). Reopen it any time with
**Joint Editor: Open Viewport**; it reveals the one it already has. Set
`jointEditor.viewportLocation` to `none` to only ever open it yourself.

Run outside VS Code, `joint-editor run` still serves the same viewer and
overlay from Python on port 9001, for a browser.

Now start editing:

- Change `"setback"` in
  [examples/starter_t_butt.fixture.json](examples/starter_t_butt.fixture.json)
  and save. The main beam's cut slides back, opening a gap.
- Uncomment the `debug.show()` line in the module. The cutting plane appears
  in the viewport as a labelled square patch. `debug.show()` draws geometry;
  a `Plane` or `Frame` is drawn as a finite patch at its origin, since
  neither has any extent of its own. Marking a plain value instead — an int,
  a string — reports it in the Problems panel rather than the viewport, as
  drawing values is `debug.value()` and that is v2.
- Put the cursor on any number in the module — add
  `TAPER = 4.0` and use it somewhere if there isn't one yet. A slider appears
  in the viewport, and dragging it rewrites that number in your file while the
  beams follow. See [Dragging a value](#dragging-a-value).
- Break something on purpose — misspell `cutting_plane`, or `raise` inside
  `add_features()`. The error lands as a red squiggle and the last good
  geometry greys out rather than vanishing.

To start your own joint, use **Joint Editor: New Joint from Starter** (or
`joint-editor new`) rather than copying the example: it renames the class
after the file and writes the Fixture with it. The Fixture is optional - any
module that defines a joint runs - but it is where the situation your joint
is tested in lives (see [Fixtures](#fixtures)). The example in
[examples/](examples/) is the repo's own scratchpad and is not kept tidy.

### Which interpreter

Joint Modules run in one of two environments, and the status bar — and the
viewport's Panel — always say which `compas_timber` that means
([ADR-0016](docs/adr/0016-runs-execute-in-an-environment-the-extension-owns.md)):

- **Managed** (the default). Joint Editor's own, built on first use with a
  pinned `compas_timber`. Nothing to install. If the interpreter VS Code has
  selected can't find `compas_timber`, the extension selects this one for the
  workspace instead, so the imports in your module resolve in the editor too.
  VS Code shows it as `joint-editor`; **Undo** in the notification goes back, and
  is remembered. With no folder open, it asks first.
- **Custom**. An interpreter of yours — typically one with an editable
  `compas_timber` you are changing alongside the joint:

  ```json
  "jointEditor.environment": "custom",
  "jointEditor.pythonPath": "${workspaceFolder}/.venv/bin/python"
  ```

  Without `jointEditor.pythonPath` it is the interpreter selected in VS Code.
  That interpreter needs `joint_editor` installed, and Joint Editor never
  installs into it — an environment you chose is yours to change:

  ```bash
  uv pip install --python /path/to/.venv/bin/python -e /path/to/joint_editor
  ```

A module that imports a library of yours that isn't installed (a workshop's own
processings, say) needs it on the path in either environment:

```json
"jointEditor.extraPaths": ["${workspaceFolder}/my_lib/src"]
```

**Joint Editor: Install Python Environment** builds the managed one ahead of
time, so the first Joint Module you open doesn't wait for it.
**Joint Editor: Rebuild Python Environment** starts the managed one over,
if it ever gets into a state you don't trust. The F5 setup below uses a Custom
Environment, so that what runs is this repo's editable `joint_editor` rather
than the wheels it last packaged.

### Fixtures

Any Python file that defines a `Joint` subclass is a Joint Module, and runs
when you open it ([ADR-0015](docs/adr/0015-a-joint-module-runs-without-a-fixture-of-its-own.md)).
Other Python files are left alone.

Which beams it runs against:

- **Its own Fixture**, if one sits next to it, matching by name
  (`my_joint.py` → `my_joint.fixture.json`, configurable via
  `jointEditor.fixtureSuffix`).
- **The Stock Fixtures** otherwise, the first one to begin with: two beams in an L, a T or an X, picked by the
  class's `SUPPORTED_TOPOLOGY` (its own, or the `compas_timber` joint it
  extends). The beams are bound to the joint's first parameters, in order.
  Other topologies need a Fixture of their own; the Problems panel says so.

The viewport's Panel says which of the two you are looking at. `role_bindings`
may be left out of your own Fixture too, to have them guessed the same way.

A Fixture is data, not code
([ADR-0011](docs/adr/0011-the-fixture-is-data-not-code.md)). The form under the
view covers angle, slope and sections; for anything else you edit the JSON. The extension gives you
completion and validation in files called `*.fixture.json`, from
[extension/media/fixture.schema.json](extension/media/fixture.schema.json). With another
`jointEditor.fixtureSuffix`, add it to VS Code's own `json.schemas` setting.

## From Grasshopper

[grasshopper/joint_editor.gh](grasshopper/joint_editor.gh) takes a joint between a
design and the Joint Editor, both ways. Copy it into the folder your joints are in
(Rhino 8, in millimetres, with the COMPAS Timber Grasshopper components):

1. **Design**: the beams of one junction. It comes with an L corner.
2. In VS Code, **Joint Editor: New Joint from Catalogue** (or from Starter), saved as
   `<name>.py` next to the `.gh` file.
3. **Fixture from Beams**: the same name, then *export*. The beams go into
   `<name>.fixture.json`, cropped to `reach` (600 mm) either side of where they
   meet and moved so that point is the origin, each with its `z_vector`. Only the beams
   are replaced: a timeline's steps, your own Fixtures and the parameters stay. In the
   Joint Editor they are the joint's **Own** Fixture, tried before the stock ones.
   Export again whenever the design changes.
4. **Joint from Module** loads `<name>.py`, and again each time you save it. Its `rule`
   goes into the COMPAS Timber **Model** component, which puts the joint on these beams,
   in the order of the Fixture's `role_bindings`, with its `params`.

The code is in the two script components; there is nothing to install. The joint
runs on the COMPAS Timber that Rhino has, which may not be the Joint Editor's version.

## Run it from the terminal

No VS Code needed. `joint-editor new my_joint.py` gives you a working pair to
start from (see [Quick start](#quick-start)); or write a module and a fixture
yourself:

```python
# my_joint.py
from compas_timber.connections import TButtJoint


class MyTButtJoint(TButtJoint):
    pass
```

```json
// my_joint.fixture.json
{
  "beams": [
    {"centerline": [[0, 0, 0], [1000, 0, 0]], "width": 60, "height": 120},
    {"centerline": [[500, 0, 0], [500, 1000, 0]], "width": 60, "height": 120}
  ],
  "role_bindings": {"main_beam": 0, "cross_beam": 1}
}
```

A beam can also take `"z_vector": [x, y, z]`, the direction its height
points in (as `Beam.from_centerline` takes it). Leave it out and
compas_timber picks one, which is only right for beams lying flat; a
free-form design, with beams leaning out of the horizontal, needs it.

Then:

```bash
uv run joint-editor run my_joint.py my_joint.fixture.json
```

A browser window opens with the beams. Errors are printed to the terminal.

To see which of the joint's parameters you can set from the fixture:

```bash
uv run joint-editor params my_joint.py my_joint.fixture.json
```

## Run it in VS Code

Two ways in. Install it as an extension and forget it's there, or run it from
source under the debugger — which is what you want if you're changing the
TypeScript.

### Installed

```bash
cd extension
npm install                                    # once
npm run package                                # -> joint-editor-0.1.0.vsix
code --install-extension joint-editor-0.1.0.vsix
```

Or skip the build: every merge to `main` is a
[release](https://github.com/gramaziokohler/joint_editor/releases) with its
`.vsix` attached, named by day and the number of the release that day
(`joint-editor-2026-12-21.1.vsix`).

That's an ordinary extension afterwards: every VS Code window has it, no
second window, no debugger. VS Code pulls in the Python extension by itself,
since this one declares it as a dependency.

The Python half travels too. The first time you open a Joint Module, the
extension builds its own Python environment with [uv](https://docs.astral.sh/uv/)
— fetching uv itself, and Python if it has to — from the wheels and the pinned
requirements inside the archive. That takes the network and a few minutes
once — run **Joint Editor: Install Python Environment** to get it over with
right after installing; after that it is reused, and only rebuilt when an update changes what is
pinned. `compas_timber` in it is the commit this repo's `uv.lock` holds, and
the status bar says so. See [Which interpreter](#which-interpreter) for running
against your own `compas_timber` instead.

Rebuilding after a change is `npm run package` again, then the same
`--install-extension` (VS Code replaces the installed copy) and a **Developer:
Reload Window**. `npm run package` compiles the TypeScript *and* rebuilds the
wheels and the requirements from the current source and lock
([vendor-wheels.mjs](extension/scripts/vendor-wheels.mjs)), so neither half of
a package can be stale. The environment is named by a hash of exactly those
files, so a changed wheel gets a fresh one on its own.

### From source

1. Open this repo's root folder in VS Code.
2. Press F5, or pick **Run Joint Editor extension** in the Run and Debug panel.
   That compiles the TypeScript and opens a second VS Code window — the
   Extension Development Host — with the extension loaded.
3. In that second window, open a Python file that defines a joint - the
   `examples/` folder it opens on has one.
4. Start typing. The browser viewport updates when you pause; saving the
   fixture re-runs too.

The `[Extension Development Host]` window is the one to work in — the first
window is just the debugger. If you change the TypeScript, press F5 again —
each launch recompiles first.

An installed copy and a debug host are two extensions, each starting its own
bridge on the same port — so keep only one of them open on a Joint Module at
a time.

### Logs

Both halves of the loop log to one place. The extension's own lines, and every
line the Python bridge writes to stderr — its `logging` output *and* the
banners its dependencies print — go to the **Joint Editor** output channel of
the window the extension is running in (**Joint Editor: Show Log** opens it),
and to a file:

```bash
tail -f .joint-editor/extension.log
```

That file is what the F5 launch config points `JOINT_EDITOR_LOG_FILE` at, so it
exists whenever you're debugging, with no setup — one file, in the order things
actually happened, greppable and pasteable into a bug report. There's a
`tail-extension-log` task that runs the command above. It's appended to across
sessions and rotated once past 5 MB.

That launch also sets `JOINT_EDITOR_LOG_LEVEL=DEBUG`, which turns on per-Run
detail in the extension (request/response timings) and in Python (Worker
spawns and kills, individual diagnostics), plus `INFO` from the viewer stack.
Unset, it defaults to `INFO`: one line per Run, and third-party warnings and
errors but not their chatter.

#### The Debug Console's lines too

The first window's **Debug Console** carries a third stream, which is neither
of the above: the console of the extension host process — shared by *every*
extension in that window, so most of it is other extensions and VS Code
itself. It's real output that nothing else records next to ours:

```
Document .../starter_t_butt.py not found in AST tracker
Encountered Error: TypeError: Missing dataLength in event
Failed to fetch remote embeddings cache from https://embeddings.vscode-cdn.net/...
```

`JOINT_EDITOR_CAPTURE_CONSOLE=1` — set by the F5 launch — folds it into the
same file, tagged `[exthost]`, so it interleaves with the Runs it happened
around. That's the point: the tag is also how you get rid of it again.

```bash
grep -v '\[exthost\]' .joint-editor/extension.log   # just the loop
grep    '\[exthost\]' .joint-editor/extension.log   # just the surroundings
```

It works by replacing the global `console` object, which every extension in
the window shares — so it's off unless asked for, and it always calls the
original through, leaving the Debug Console itself unchanged. Two blind spots:
anything logged before this extension activates (`onLanguage:python`), and
anything written straight to the process's stdout or stderr. Outside an F5
session, `jointEditor.captureExtensionHostConsole` turns it on.

Outside an F5 session there's no log file unless you ask for one — set
`jointEditor.logFile` (it understands `${workspaceFolder}`).

The extension uses whichever Python interpreter you've selected in VS Code (via
the Python extension), so it runs against *your* working copy of
`compas_timber` — the point being that you can edit that too, and see it.

Settings live under `jointEditor.*`: typing debounce, how long a failure has to
last before the geometry greys out, the fixture filename suffix, the viewport
host and port, and the log file.

## The viewport's UI

The viewport is `compas_threejs`, hosted rather than rebuilt (ADR-0010), but
the page it serves is ours. `joint_editor.frontend` copies the frontend out of
whatever `compas_threejs` is installed, injects a stylesheet and a script into
its `index.html`, and serves that instead — via `App(frontend_dir=...)`,
`add_static_mount` and `add_route`, all documented upstream extension points.
The copy is rebuilt at every startup and never vendored, so upgrading the
dependency changes what gets served.

On top of that sits the **Panel**: the tool's own UI over the viewer's canvas.
It is declared in Python and drawn by a renderer that knows nothing but
element types (ADR-0012) — the same "Python decides, the other side draws"
split as the VS Code extension.

```python
from joint_editor.panel import Readout, Slider, Toggle

panel.add(Readout("geometry", "Geometry", value="2 beams live", tone="ok"))
panel.add(Toggle("ref_sides", "Ref sides", value=True, on_change=show_ref_sides))
panel.add(Slider("angle", "Angle", min=0, max=90, step=1, on_change=sweep))
```

Three files, three jobs:

| | |
|---|---|
| [frontend.py](src/joint_editor/frontend.py) | the hosting — our copy of the viewer page |
| [panel.py](src/joint_editor/panel.py) | the mechanism — element types, state, interactions, routes |
| [ui.py](src/joint_editor/ui.py) | this app's panel — what's actually in it, and what it says |

**To add a control**, edit [ui.py](src/joint_editor/ui.py). That is Python
only; nothing in the browser changes. **To add a new kind of control**, add an
`Element` subclass in [panel.py](src/joint_editor/panel.py) and a matching
renderer in [overlay/overlay.js](src/joint_editor/overlay/overlay.js) —
`tests/test_panel.py` fails if only one of the two lands.

The panel is served on the viewer's own port: `GET /joint-editor/panel` is the
whole panel, polled at 500 ms and re-rendered only when its `version` changes;
`POST /joint-editor/panel/event` carries an interaction and answers with the
state that interaction produced. Interactions are not polled, so dragging a
`Slider` reaches Python at once.

The panel says whether the beams you're looking at are Live or Stale, which
the viewport implies by ghosting but never says, and holds the Knob below.
Beside it, a separate **Display** box changes how the beams are drawn, never
what a Run computes:

- **Beam roles** — each beam named by its Role Binding (`main_beam`,
  `cross_beam`, …, or `beam 0` without one), on its top face towards its free
  end. A label moves with its beam when you drag the beam aside.
- **Reference sides** — the indexed faces and their frames, on or off.
- **Features** — off draws each beam's blank instead: the box the joint
  started from, extensions included, with no cuts.
- **Render** — `shaded`, `wireframe` (the Brep's own edges, so a cut reads
  as the lines it made rather than as its triangulation), or `ghosted`
  (see-through, so the joint inside a beam shows).
- **Analysis** — draws what compas_timber's geometry utilities answer for
  every pair of beams, in magenta, so you can see which side or direction a
  joint would pick ([analysis.py](src/joint_editor/analysis.py)):
  `incidence` labels each side with `beam_ref_side_incidence`'s angle and
  marks the facing side ▶; `cross` does the same for
  `beam_ref_side_incidence_cross`; `towards` draws
  `point_centerline_towards_joint` as an arrow.

In VS Code's viewport two more ways of looking live in the viewer itself, as
plugins in [extension/webview/](extension/webview/), since Python plays no
part in them. Click a beam and drag its gizmo to move it aside
(`arrange.ts`). The **Section** bar at the top cuts the model across X, Y or
Z (`section.ts`): the slider places the cut across the model, and **flip**
keeps the other side. The cut faces are left open, not capped. Neither is in
`joint-editor run`'s browser viewer.

Two escape hatches, because the UI-*hiding* half of this is a workaround
(ADR-0009: upstream has no way to say which stock controls a consumer wants,
so `overlay/overlay.css` selects them out of a minified bundle and will break
silently on an upgrade):

- `?je_stock_ui=1` on the viewport URL — loads the page with nothing hidden
  and no panel, per-load.
- `python -m joint_editor.server --stock-frontend` — serves the stock
  `compas_threejs` frontend, with no injection at all.

If a viewport control goes missing after a dependency bump, those are how you
tell "we hid it" from "upstream moved it".

The working guide — how to add a control, what not to break, how to debug it —
is [docs/panel.md](docs/panel.md).

## Dragging a value

Put the cursor on a number in your Joint Module:

```python
TAPER = 4.0
```

A slider labelled `TAPER` appears in the viewport. Drag it and three things
happen at once: the number in your file changes, the joint re-runs, and the
beams move. Move the cursor off the line and the slider goes away.

That pairing — a value in the source, a control in the viewport — is a
**Knob** (CONTEXT.md), and which control you get is decided by the value's
Python type. Today a number gets a slider; the mechanism is a registry, so a
`bool` getting a checkbox is a class and one line
([docs/knobs.md](docs/knobs.md)).

**The range** is 100% either side of the value, so where you started is the
middle of the slider — `4.0` gives you `0..8`. When that's the wrong range,
say so in a comment:

```python
TAPER = 4.0  # [0.0..12.0]
ANGLE = 35.0  # [0..90]
SPACING = 20  # [10..60]
```

The syntax is [Strata Nova](https://github.com/gramaziokohler/strata-nova)'s,
and the declaration has to be the whole comment — a comment that merely
mentions a range is a comment. A range that cannot be used (`# [40..0]`, a
value outside it) is a warning on its line. It is a plain comment either way,
so it costs nothing in the file you ship.

**Ints stay ints.** `SPACING = 20` never comes back as `20.3`, and
`ANGLE = 35.0` never comes back as `35`. Asking an int for fractions is
explicit: put a decimal point in its range. A float is written back with as
many decimals as its value or range has.

**The value is written to your buffer, not held somewhere.** The file is always
what the viewport is showing, ⌘S saves it like any other edit, and ⌘Z returns
to where the drag began
([ADR-0013](docs/adr/0013-a-knob-is-chosen-by-the-cursor-and-writes-to-the-buffer.md)).

Any literal assigned to a single dotted name gets one — a module constant, a
local inside `add_features()`, or `self.taper = 4.0` where a joint keeps its
own numbers. An increment does too: `self.setback += 10` gets a slider on the
`10`, labelled `self.setback +=` so it can't be read as the variable's value.
`depth = width * 2` does not, since there is nothing to write a value into —
that line gets a Probe instead. A Fixture parameter isn't in the module at
all, so it gets its own control instead (below). The full list of what does
and doesn't, plus how to add a kind, is [docs/knobs.md](docs/knobs.md).

### The joint's own parameters

The joint instance's parameters, the values its `__init__` takes beyond the
beams (`setback`, `pocket_depth`, …), are always in the Panel, cursor or
not. A number gets a slider, a `bool` gets a checkbox. Only parameters
annotated as a number or a bool are offered, and only those holding a
value, from the Fixture's `params` or else the class default.

Dragging one re-runs the joint with that value. It's held by the tool, not
yet written anywhere, so typing in the module keeps it. While there are any,
**Save parameters to Fixture** writes them into the Fixture's `params`. With
a Stock Fixture, that creates the module's own Fixture file.

The range is a Knob's: 100% either side of the value. Drag to either end and
let go, and the range re-centres there, so a parameter starting at `0`
(range ±1) can still get to `120` a few drags later.

## Looking at a value

Most of what a joint computes is not a number you would drag. Put the cursor
on the line that computes it instead:

```python
face = self.cross_beam.ref_sides[facing_index]
```

The frame appears in the viewport, labelled, as a square patch at its own
origin — and disappears when you move the cursor off the line. Nothing was
added to your file, and nothing has to be taken back out.

That is a **Probe** (CONTEXT.md): the same cursor as a Knob, asking the same
question, on a variable whose value the source cannot state. A value that is
geometry is drawn; anything else — an index, a dict of incidences — is read
out in the Panel:

```python
incidence = beam_ref_side_incidence(self.main_beam, self.cross_beam)  # {0: 3.14, 1: 1.57, …}
facing_index = min(incidence, key=lambda i: incidence[i])  # 1
```

The Panel also says when the line *didn't run* this Run, which is usually the
more useful thing to have found out: a branch not taken looks exactly like a
value that isn't geometry, until something tells you which it was.

A Probe reads, and never writes: no edit, no undo entry, nothing to commit.
That is the whole difference from a Knob, and the reason it costs nothing to
land on one by accident. It does cost a Run, since only a Run knows what the
variable held — a warm one, so single-digit milliseconds.

Probes do not replace `debug.show()`. A Probe is bound to where your cursor
is, so it cannot mark an unnamed expression, cannot hold two things on screen
at once, and is gone the moment you look away; `debug.show()` does all three
and ships with the module. The deliberate mark and the glance
([docs/probes.md](docs/probes.md),
[ADR-0014](docs/adr/0014-the-cursor-probes-a-value-only-the-run-knows.md)).

## Asking an agent

While a Joint Module is running, the extension serves an MCP server on
loopback, and registers it with VS Code, so an agent in the editor (Copilot,
Claude Code, others) can answer in the viewport rather than only in text. For
an agent configured by hand, **Joint Editor: Copy MCP Server URL** copies its
address. The address is fixed, `http://127.0.0.1:7457/mcp` (setting
`jointEditor.mcpPort`), so a project's `.mcp.json` can name it for Claude Code.
It has four tools, all for looking:

- `evaluate(expression)` — a Python expression against the open module, with
  `self` the joint after `process_joinery()`, on a model of its own that is
  thrown away; geometry it returns is drawn.
- `show(geometry, label, color)` — draws COMPAS geometry given as its JSON.
- `snapshot()` — the viewport as an image.
- `clear()` — takes away what the agent drew.

What an agent draws is blue, stays through Runs, and goes when it calls
`clear()` or you press the Panel's **Clear agent drawings**. None of the
tools edits anything; fixing the joint stays yours
([ADR-0018](docs/adr/0018-agents-explain-in-the-viewport-through-an-mcp-server.md)).

## Tests

```bash
uv run pytest
uv run mypy src
cd extension && npm run typecheck
```

The Python side is tested; the extension deliberately isn't — there's little in
it to test.
