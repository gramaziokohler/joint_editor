# The Panel: adding UI to the viewport

How to put a control on the viewport, and what not to break while doing it.
The *why* is [ADR-0012](adr/0012-viewport-ui-is-declared-in-python-and-rendered-by-our-overlay.md);
this is the working guide.

## The shape of it

```
joint_editor.frontend    our copy of the compas_threejs page, with our
                         <link> and <script> injected into its <head>
        │
joint_editor.panel       the mechanism: Element types, Panel, two HTTP routes
        │
joint_editor.ui          this app's panel — what's in it, and what it says
        │
overlay/overlay.js       a renderer that knows element *types* and nothing else
```

Python decides, the browser draws — the same seam ADR-0005 draws for the VS
Code extension. The renderer never knows what an element *means*; it knows
that a `readout` has a `value` and a `tone` and where to put them.

The bridge owns one `EditorPanel` for its lifetime, hands it to
`Viewport.connect(panel=...)`, and tells it about each Run that reached the
viewport ([server.py](../src/joint_editor/server.py)).

## Elements that come and go

Most of the panel is added once in `EditorPanel.__init__` and lives as long as
the bridge. A Knob does not: it follows the cursor onto a variable and off it
again, through `Panel.remove(id)`.

Two things to copy from `EditorPanel.show_knob` if you add another:

- **Update in place when you can.** Removing and re-adding an element to change
  its value replaces the DOM node the developer is dragging. Compare whatever
  identity means for your element — for a Knob it is `Knob.shape`, which
  deliberately excludes the value — and only rebuild when that changed.
- **Swap under `self._lock`.** A remove and an add are two version bumps, and a
  poll landing between them sees a panel with a hole in it.

## Adding a control

**Python only.** Add it in [ui.py](../src/joint_editor/ui.py), in
`EditorPanel.__init__`, and keep the handle `add` returns:

```python
self._ref_sides = self.add(
    Toggle("ref_sides", "Ref sides", value=True, on_change=self._show_ref_sides)
)
```

Nothing in the browser changes. The next poll draws it.

`add(element, group)` puts it in a group, and `add_group(name, slot, title)`
says where that group is drawn. There are three slots (`panel.SLOTS`), one
container each in the overlay:

| slot | where | holds (`ui.py`) |
|---|---|---|
| `toolbar` | one bar, top centre | `DISPLAY`: the ways of looking, then the section plugin's controls |
| `status` | full-width bar along the bottom | `STATUS`: compas_timber, the Fixture, Geometry, and "bridge offline" |
| `card` | bottom left, above the status bar | `PARAMS` ("Parameters"), then `CURSOR` ("At cursor") |

In the card a group is a section headed by its title, with an optional
detail chip (`set_detail`, e.g. "line 119"); a section with nothing in it is
hidden, and so is a card with no visible section. A group nobody declared goes
in the card, untitled. A renderer is told its slot where that changes the
drawing: a `Toggle` with an `icon` is an icon button in the toolbar and a
checkbox elsewhere, and a `Readout` in the status bar is its value with the
label as a tooltip, unless `mono="label"` says the label is the name.

The section plugin (`extension/webview/section.ts`) draws into the toolbar
through a Vue `Teleport` to `.je-toolbar-plugins`, with the overlay's classes,
so one stylesheet styles both. The arrange plugin's "reset moved beams" button
is teleported to `<body>` and sits bottom centre, above the status bar. Colours are `--je-*` tokens
in `overlay.css`, read from VS Code's theme variables with Dark Modern
fallbacks for the browser path.

Two rules about the handler:

- **Keep it to one quick call.** It runs on the server's thread while Runs are
  being pushed from the bridge's, and it holds the panel's lock while it runs.
  A handler that talks to the viewport is racing a Run doing the same; short
  is what currently makes that safe, not any guarantee in `Panel`.
- **`on_change` means an interaction**, not a value change. Setting a `Toggle`
  from Python does not call it, deliberately — code that just set the value
  already knows it did.

## Adding a new *kind* of control

Two edits, in two languages, and `tests/test_panel.py` fails if only one lands
(`test_every_element_type_has_a_renderer_in_the_overlay`).

1. **[panel.py](../src/joint_editor/panel.py)** — subclass `Element`, set
   `TYPE`, implement `props()` (the type-specific fields the renderer needs;
   `id`, `label` and `type` are composed in by the base). Implement `handle`
   if it takes input. Mutate through `self._set(...)`, never by assigning to
   the attribute — see the invariants below.
2. **[overlay/overlay.js](../src/joint_editor/overlay/overlay.js)** — one entry
   in `RENDERERS`, keyed by that same `TYPE`. It builds its DOM into `root`
   *once* and returns the function that applies a new state to it.

An element type Python declares and the page cannot draw renders as a loud
"no renderer for …" chip rather than vanishing.

## Invariants — the things that quietly break

**`version` changes exactly when something changed.** The renderer re-renders
only when it moves, so a change that doesn't bump it never reaches the screen,
and a bump for an unchanged value rebuilds controls under someone's cursor.
This is why element state is mutated through `Element._set`, which applies the
fields and bumps the version together, under the panel's lock — assigning to
`self.value` directly does neither.

**A renderer updates in place, it does not rebuild.** Each `RENDERERS` entry
returns an `apply` closure over DOM it built once. Recreating a node on every
poll would drop focus, caret and in-progress drags every 500 ms.

**The held element is never overwritten.** `overlay.js` tracks the element
under the pointer and skips applying state to it until release — otherwise a
poll landing mid-drag snaps a slider thumb back to the last round trip. On
release it forces a re-render, because whatever arrived while it was held was
skipped.

**Routes are registered before `App.start()`.** The viewer mounts its frontend
at `/` as the server starts, and Starlette matches in registration order, so
anything registered afterwards is shadowed by that catch-all. `Viewport.connect`
is on the right side of that line; nothing else is.

**The asset mount and the panel routes are siblings.** `/joint-editor/ui` is a
`StaticFiles` mount and matches everything beneath it, so a panel endpoint
nested under it would be answered with a 404 by the mount. Guarded by a test.

## Element types

| type | direction | notes |
|---|---|---|
| `Readout` | out | text plus a `tone` (`ok`/`warn`/`bad`/`muted`) — a name, not a colour |
| `Toggle` | in | `on_change(bool)`, fired only on an actual change |
| `Slider` | in | `on_change(float)`, clamped to range; `step` is a renderer hint, not enforced |
| `Choice` | in | one of a fixed list of `options`, drawn as segments; `on_change(str)`, a value not offered is refused |
| `Button` | in | `on_press()`; no state, so a press never changes `version` |

`Button` is tested but unused.

## Transport

Two requests, never the viewer's websocket - that speaks `compas_threejs`'s
protocol and is not ours to extend. In VS Code (ADR-0017) the webview relays
them to the bridge as its `panel` and `panel_event` commands, over stdio. In
a browser (`joint-editor run`) they are two HTTP routes on the viewer's own
port:

| | |
|---|---|
| `GET /joint-editor/panel` | the whole panel. Polled at 500 ms, re-rendered only when `version` changes |
| `POST /joint-editor/panel/event` | `{"id": …, "value": …}`, and answers with the state that interaction produced |

Interactions are **not** polled, so a `Slider` drag reaches Python at once and
only the return leg waits a poll. Drag posts are throttled to 60 ms,
trailing-edge, so the value the drag ended on always arrives. If Python ever
needs to drive the panel back at frame rate, that is the point at which this
wants a real push channel.

## Debugging it

Served from Python (`joint-editor run`, port 9001 by default) the whole thing
is plain HTTP, so it answers `curl`. In VS Code there is no port to curl; the
`panel_event` requests are in the log at DEBUG, and the polls are not.

```bash
curl -s localhost:9001/joint-editor/panel
curl -s -X POST localhost:9001/joint-editor/panel/event \
  -H 'Content-Type: application/json' -d '{"id":"ref_sides","value":true}'
curl -s localhost:9001/ | grep "joint-editor overlay"   # was the page injected?
```

An interaction for an unknown element is a 404 and one whose handler raised is
a 500, both logged Python-side with a traceback — the overlay renders any
failed request as "bridge offline", which on its own says nothing about what
broke.

Two escape hatches, for telling *our* bug from *upstream's*:

- `?je_stock_ui=1` on the viewport URL — nothing hidden, no panel, per-load.
- `python -m joint_editor.server --stock-frontend` — the stock
  `compas_threejs` frontend, no injection at all.

Reach for these when a viewport control goes missing after a dependency bump:
the CSS that hides stock UI selects class names out of a minified bundle
(ADR-0009) and fails silently when they change.

## Known gaps

- **Panel state is polled**, so a change made in Python takes up to 500 ms to
  show. Fine for everything here; a Sweep driven *from* Python would not be.
- **A handler holds the panel's lock** while it runs, and blocks polls for that
  long. The one handler that would run long enough to notice — a Knob's, which
  causes a Run — hands the Run to its own thread rather than doing it there
  (`KnobRuns` in `server.py`, and [docs/knobs.md](knobs.md)).
- **Only the spawning path gets a panel.** Attaching to a viewer already
  listening on the port gets whatever frontend that server serves — the stock
  one, with no overlay. `Viewport.connect` still takes a `panel`; nothing
  renders it. Worth knowing when the overlay is missing and nothing looks broken.
- **Hiding the viewer's own controls is still a workaround** (ADR-0009). Adding
  UI is sanctioned; removing theirs is class-name coupling to a build artifact.
