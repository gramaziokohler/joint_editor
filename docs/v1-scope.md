# v1 Scope

The bet: this is already better than the current write → install → rerun-Grasshopper → look loop, and shipping it teaches us which of the deferred features are actually reached for. Nothing here is blocked on an upstream change (see ADR-0009).

## In

**`joint_editor` — Python package**

- Worker: warm process, pure Runs (ADR-0002), respawn on death, 2 s wall-clock timeout
- Loads a Joint Module from source text and a Fixture from JSON; selects the class under edit per ADR-0011
- Builds the `TimberModel`, calls `process_joinery()`, collects per-beam geometry, liveness, and errors
- Emits **two Drawables only**: final beam geometry, and `ref_sides` as indexed frames
- Registers as a `compas_threejs` Remote and pushes over the existing WebSocket; connects to a live server on the port rather than spawning a second one
- Runnable and testable from a terminal, with no VS Code present

**`debug` package**

- `debug.show(geometry, label)` only. `debug.value()` is v2.
- No-ops outside a Worker (ADR-0003)

**Extension — TypeScript, deliberately thin**

- Spawns the server and the Worker; opens a browser window for the viewport — **no webview in v1**
- Watches the dirty buffer, 300 ms idle debounce; watches the Fixture file on save
- Publishes errors as VS Code diagnostics; ghosting on a 1 s fuse of continuous failure (ADR-0004)

**Content**

- One Starter: T topology, module plus Fixture (they ship as a pair)
- The Starter's module is the smallest thing that genuinely runs — `SUPPORTED_TOPOLOGY`, an `__init__` with one real parameter, `__data__`, and an `add_features()` applying a single `JackRafterCut` — plus a commented-out `debug.show()` line, because nobody discovers the debug channel from documentation
- It omits `restore_elements_from_keys()` and `_set_unset_attributes()`: required for serialization, irrelevant to the live loop, and a template opening with two deserialization methods teaches the wrong thing first

## Out

Deferred, in no particular order: the Fixture editing UI, the Role Binding UI, the Parameter Panel and its annotation/docstring typing, Drift diagnostics, the five other Drawable layers (blanks, cutting planes, subtraction volumes, centerlines, error geometry pairs), `debug.value()` and the Sweep value strip, the Sweep slider, the camera-locked rotation slider, the processing parameter table, the "this joint won't serialize yet" diagnostic, Starters for other topologies, the no-code composition layer (ADR-0008), and an in-editor webview.

## The cut that does the work

**v1 ships no Fixture UI at all.** The Fixture is data (ADR-0011), and VS Code already edits data: `my_joint.fixture.json` sits next to `my_joint.py`, hand-edited with a JSON schema for completion, watched, re-running on save. That removes the Fixture editor, the Role Binding UI, and the Parameter Panel from v1 without losing a single capability, because everything they would manipulate is reachable by typing.

## Known risk

The Sweep slider and the camera-locked rotation slider were described as where much of the real pain lies, and they are in **Out**. If v1 lands and feels like a viewer rather than a tool, that is the first thing to pull forward — and it is now small for a different reason than ADR-0010 assumed: not `compas_threejs`'s `Slider`, which cannot be updated or removed once added, but this project's own Panel (ADR-0012, [docs/panel.md](panel.md)), where a slider is a `Slider(...)` in `joint_editor.ui` and no browser-side change at all.

That is what happened, one layer down from where this paragraph expected it: a **Knob** (ADR-0013, [docs/knobs.md](knobs.md)) drags a numeric literal in the Joint Module rather than a Fixture parameter, chosen by putting the cursor on it. The Sweep as CONTEXT.md defines it — dragging a Fixture parameter — remains **Out**.
