# A Knob is chosen by the cursor, and it writes to the buffer

v1-scope.md put the Sweep slider in **Out** and then named it in **Known risk**: "if v1 lands and feels like a viewer rather than a tool, that is the first thing to pull forward". ADR-0012 made the slider itself cheap — a `Slider(...)` in `joint_editor.ui` and no browser-side change. What it did not answer is the two questions a slider needs answered before it is worth anything: which value does it drive, and how does the developer say so.

This records both answers, and the third thing they force: what happens to the source file while the slider moves.

## Decision

**The cursor chooses.** Put the caret on `depth = 12.0` and a slider for `depth` appears in the Panel; move it off and the slider goes. No declaration, no registration, no mode — the gesture that means "I am looking at this value" already exists and developers already make it.

**The value's Python type chooses the control.** `joint_editor.knobs.CONTROLS` is a registry keyed by what the variable holds: a number gets a `Slider`. That is the system this is a first instance of — a `bool` should get a `Toggle`, a `Color` a swatch — and adding one is a `Control` subclass plus an entry in that tuple.

**Dragging rewrites the literal in the developer's buffer.** The bridge computes the new source, sends the edit to the extension, and Runs the new source itself. The file is the value; there is no shadow copy of it anywhere.

## Why the buffer, and not a value held beside it

The tempting alternative is to keep the dragged value in the bridge and leave the file alone until the developer commits it somehow — no undo noise, no dirty buffer, no writes to someone else's file.

It fails on what this tool is for. "What comes out is ordinary source code" (README) has to be true *while you are dragging*, not only afterwards: a viewport showing geometry that the file on disk does not produce is exactly the stale-state class of bug ADR-0002 refuses elsewhere, just relocated from the Worker to the bridge. It also has no answer for the obvious next question — the developer drags to something they like, and now what? Any answer is a commit step, a mode, a button, and a way to lose the value by looking away.

Writing the buffer has none of that. The drag ends and the file says what the viewport shows; ⌘S saves it like any other edit; ⌘Z walks it back. A Run stays a pure function of (source, Fixture) — ADR-0002 is untouched, since what changed is the source it is given, not what a Run remembers.

## Why the range is guessed, with a comment as the escape hatch

A slider needs bounds and the source rarely states any. Two rules, in order: a trailing `# 0..40` wins (spelled `# [0..40]` since ADR-0021), and otherwise the range is derived as 100% either side of the current value, which puts that value in the middle of its own slider.

Guessing first and declaring second, rather than the reverse, is what keeps this free of ceremony: a variable is draggable the moment it exists. And the declaration, when it is wanted, is a plain comment — not a decorator, not a `knob()` call, not a stanza in the Fixture. It survives being shipped in the module (`# 0..40` is a comment to anyone who does not have this tool), which nothing tool-specific in the syntax would.

A derived range is **held** while the cursor stays on the variable. Recomputing it from the value the slider is producing would halve the range every time the thumb passed the middle, and the thumb would chase it down.

## Consequences

- **Undo gets one entry per tick of a drag**, because each tick is an ordinary `WorkspaceEdit`. ⌘Z after a Sweep walks back through it rather than jumping to where the drag began. The alternative — commit on release — was rejected above for the mode it introduces; if the undo noise turns out to matter more than that, it is a `pointerup` away. *Since superseded: ticks are grouped into one undo step by time, with no commit and no mode (docs/knobs.md).*
- **The bridge holds the buffer between Runs.** It has to: VS Code only hears about a tick after the fact, and the next tick 60 ms later cannot wait for the buffer to come back. Runs stay pure; the bridge does not.
- **There are now two ways a Run starts** — the extension asking, and a drag causing — and they share one Worker behind one lock. A drag's Runs are coalesced to the newest value (`KnobRuns`), which is right rather than merely cheap: a Sweep is a way of looking, and what you are looking at is where the thumb is now.
- **A drag's diagnostics need their own channel**, since nothing requested those Runs. Hence the `diagnostics` event, alongside `edit`.
- **Only literals get a Knob.** `depth = width * 2` has nothing a control could write back into, and neither does a value that reaches the joint through the Fixture. The Sweep as CONTEXT.md defines it — dragging a *Fixture* parameter — is still unbuilt; this is the same affordance one layer down, on the module's own numbers.
- **The extension writes to the developer's file for the first time.** It was previously read-only over the buffer, and that was a simple thing to be able to say.
