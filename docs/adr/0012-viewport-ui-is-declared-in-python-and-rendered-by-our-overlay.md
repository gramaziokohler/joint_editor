# Viewport UI is declared in Python and rendered by our own overlay

ADR-0010 hosts `compas_threejs` rather than building a viewer, and says the tool's own controls — the Sweep slider, the Parameter Panel — are "a Worker calling these", meaning `compas_threejs.ui`. That was right about where the work should go and wrong about which API can carry it. This records what its widget API turns out to cover, and what this project does with the rest.

## What `compas_threejs.ui` can do

`App.add_ui_element(Slider(min, max, step, default_value, action=…))` sends the widget over the viewer's own websocket and routes its callback back through `inbox`. Six types: `Button`, `LoadJsonButton`, `Slider`, `NumberField`, `Checkbox`, `Selection`. It is a real declare-from-Python UI, it is push-based, and none of it required anything of us.

Three limits, all of them in the bundled frontend rather than in the Python:

- **Every type is an input.** There is no element that displays a value. Whether the beams on screen are Live or Stale — the one thing the viewport implies (by ghosting) but never states — has no expression at all.
- **Elements are append-only.** `manageUi` assigns `++this.componentId` and pushes onto the list. Nothing updates an element in place or removes one, so a widget's label or value cannot change after it is added, and a control that stops applying cannot go away.
- **Placement is the frontend's.** Widgets land in its own bar, in arrival order, styled by it.

The type list is also closed: the frontend validates `type` against a fixed set and rejects anything else, so a new element type is an upstream change, not a consumer one.

## Decision

The tool's own UI is declared in Python (`joint_editor.panel`, `joint_editor.ui`) and drawn by our own overlay script (`src/joint_editor/overlay/`), served from our own copy of the frontend (`joint_editor.frontend`, per ADR-0009's Tier 2).

ADR-0010's split survives intact — Python decides, the browser draws, the same seam ADR-0005 draws for the extension. Only the transport changes: two HTTP endpoints on the viewer's own port instead of the widget messages on its websocket.

`compas_threejs.ui` stays available and is not wrapped or reimplemented. A control that fits its six types and wants to live in the viewer's own bar should use it directly.

## Why not the other two options

**Contribute the missing pieces upstream first.** The right long-run answer for a readout type, and ADR-0009's open items now carry the ask. It is not the answer for *this* project's UI, because the placement and update limits are not one missing widget — they are what the frontend's UI list is. Waiting on that blocks the live loop's own feedback on the viewer's release cycle.

**Reach into the viewer page from the extension side.** Cannot work: the viewport is a Simple Browser tab and a different origin.

## Consequences

- **A second transport exists.** Geometry goes over the viewer's websocket in `compas_pb`; UI goes over our HTTP endpoints. Two channels to the same page, and a reader has to know which carries what.
- **Panel state is polled, at 500 ms.** The viewer's websocket speaks a protocol that is not ours to extend, and a second socket is the thing most likely to fail in the Simple Browser, which is where this has to work. The cost is one-directional — an *interaction* posts immediately, so a Sweep drag reaches Python at once and only the return leg waits. If a Sweep ever needs Python to drive the panel back at frame rate, that is the point at which this wants a real push channel.
- **A new element type costs two edits, in two languages** — a class in `panel.py` and a renderer in `overlay.js` — and `tests/test_panel.py` fails if only one lands. A new *use* of an existing type is Python only, which is the case this is shaped to make cheap.
- **We now own presentation**, including the parts nobody asked to own: layering against the bundle's z-indices, and staying legible over a user-settable background.
- **The UI-hiding half remains a workaround** (ADR-0009), unchanged by this. Adding UI is sanctioned; removing the viewer's own is still class-name coupling to a minified bundle, and still defeatable with `?je_stock_ui=1` and `--stock-frontend`.
