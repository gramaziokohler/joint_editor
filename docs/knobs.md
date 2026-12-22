# Knobs: dragging a value in the source

Put the cursor on a number in a Joint Module and a slider appears in the
viewport. Drag it and the number in your file changes, the joint re-runs, and
the beams move. The *why* is
[ADR-0013](adr/0013-a-knob-is-chosen-by-the-cursor-and-writes-to-the-buffer.md);
this is the working guide.

The same cursor on a variable the source cannot state a value for — a frame,
a computed number — gets a **Probe** instead, which is watched rather than
turned. That half is [probes.md](probes.md).

## Using one

```python
DEPTH = 12.0            # a Knob from 0 to 24, derived: 100% either side
SPACING = 20            # an int Knob, and it stays an int
ANGLE = 35.0            # [0..90]
TAPER = 4.0             # [0.0..12.0]
```

Two rules decide the range, in this order:

1. **The comment, if it declares one.** `# [0..40]` — the syntax is Strata
   Nova's ([ADR-0021](adr/0021-range-comments-use-strata-nova-s-syntax.md)),
   and the declaration has to be the *whole* comment. A comment that merely
   contains a range (`# see the drawing, [0..40] ish`) is prose, and is
   treated as prose.
2. **Otherwise, the value itself**: 100% either side, so the value you started
   from sits in the middle of its own slider. `12.0` gives `0..24`. Zero has
   no proportion, so it gets `-1..1`; a joint parameter in the Panel gets the
   Fixture's largest beam section either side instead, the joint's scale.

A derived range is **held** while the cursor stays on that variable — otherwise
it would be recomputed from the value the drag is producing, halving every time
the thumb passed the middle. Typing a value outside the held range drops it and
derives a new one. A *declared* range is re-read on every keystroke, so editing
the comment moves the slider straight away.

A declared range steps by 1 for an int, and for a float by the most decimals
written in the value or either bound: `t = 0.5  # [0.0..1.0]` steps by 0.1,
`t = 0.25  # [0.0..1.0]` by 0.01. A derived range steps by the range divided by
roughly 100, rounded down to a power of ten, and never below 1 for an int.
Either way, every value a drag writes has the same number of decimals, so
`12.00` does not become `30` and then `30.25` on the way through.

A range comment the Knob cannot use is a warning on its line, in the Problems
panel, and the slider falls back to a derived range:

| | warning |
|---|---|
| `depth = 12.0  # [40..0]` | `[40..0] runs backwards: put the smaller number first.` |
| `depth = 500.0  # [0..40]` | `500.0 is outside [0..40].` — the slider still uses the declared range, and the first drag writes a value inside it |
| `depth = 12.0  # [0..]` | `Expected a range such as # [0..20] or # [0.0..1.0].` |
| `depth = width * 2  # [0..40]` | `A range needs a number assigned on its line, …` |

Only a comment that starts with `[` and contains `..` is checked, so a
commented-out list (`# [1, 2, 3]`) is left alone.

## What stays an int

`SPACING = 20` never becomes `SPACING = 20.3`, and `ANGLE = 35.0` never becomes
`ANGLE = 35`: the literal's own type is preserved, because changing it behind
the developer's back is a change to the code's meaning and not to its value.
The one way to ask an int to become fractional is to say so — `# [0.0..60.0]`,
a decimal point in the range — which is explicit enough to be what was meant.

## What gets a Knob

Any assignment of a literal to a single dotted name, at any nesting level:

```python
TAPER = 4.0                 # a module constant
self.taper = 4.0            # what a joint keeps on itself, in __init__
self.cut.depth = 2.0        # as deep as the chain goes
taper: float = 4.0          # annotated, either kind
self.setback += 10          # an increment counts too - see below
```

A local inside `add_features()` is as draggable as a module constant, since the
rewrite is textual and the Run that follows is a fresh one either way.

An **augmented assignment** gets a Knob on its right-hand side, labelled with
the operator: `self.setback += 10` reads as `self.setback +=` beside a slider
showing `10`. The label carries the operator because the number is an increment
and not the variable's value — a slider labelled `self.setback` showing `10`
while `self.setback` is `50` is a control lying about the line it came from.
Arithmetic operators only (`+= -= *= /= //= %= **=`); `<<=` takes a literal too,
but nobody sweeps a bit shift.

Nothing else is, and each exclusion is deliberate:

| | why not |
|---|---|
| `depth = width * 2` | not a literal; there is nothing to write a value into. It gets a **Probe** instead ([probes.md](probes.md)) — read, not dragged |
| `depth = width = 12.0`, `a, b = 1, 2` | "the variable at the cursor" has no answer, and a control for something ambiguous is worse than none |
| `config["depth"] = 4.0` | the key is an expression of its own, and one that is not a constant has no stable identity to be the same Knob across two keystrokes |
| `flags <<= 2` | takes a literal, but a range of bit shifts is not something anyone drags |
| `def __init__(self, setback: float = 0.0)` | a parameter default, not an assignment — and one the Fixture overrides, so dragging it would move a number and nothing else |
| `flag = True` | a bool wants a `Toggle`, which is a kind this registry does not have yet. `isinstance(True, int)` is the trap here — without the explicit exclusion, a bool would get a slider from 0 to 2 |
| `name = "cross_beam"` | no `Control` claims a `str` yet. Not a Probe either: the source already says what it holds |
| a Fixture parameter | it is not in the module. The Sweep (CONTEXT.md) is still unbuilt |

Source that does not parse has no Knobs, which is the ordinary state of a
buffer being typed into rather than an error.

## Adding a kind

The registry is `CONTROLS` in [knobs.py](../src/joint_editor/knobs.py), keyed by
the Python type of the value. A new kind is:

1. A `Control` subclass — `claim` (is this my type? what shape?), `element`
   (which panel element drives it), `literal` (the value as source text), and
   `fits` (can this shape still express that value).
2. One entry in `CONTROLS`.

If the kind needs a panel element type that does not exist yet, that is a class
in `panel.py` plus a renderer in `overlay.js` as usual — see
[panel.md](panel.md). A `bool` → `Toggle` kind needs neither, since `Toggle`
already exists.

Everything in `knobs.py` is a pure function of source text. A new kind is
tested by writing source in a string and asserting what comes back, with no
browser, Worker or VS Code involved.

## How a drag travels

```
    slider in the browser
        │  POST /joint-editor/panel/event      (every 60 ms, throttled)
        ▼
    Slider.on_change  ──▶  Bridge._turn_knob   (viewer's server thread)
        │                      │
        │                      ├──▶ knobs.turn(source, knob, value)
        │                      ├──▶ "edit" event ──▶ extension ──▶ WorkspaceEdit
        │                      └──▶ KnobRuns.submit(source)
        ▼                                          │
    the state that produced,                       ▼
    straight back to the renderer          Worker ──▶ viewport
                                                   └──▶ "diagnostics" event
```

Three things worth knowing about that path:

- **The bridge holds the buffer**, and rewrites its own copy. VS Code only
  hears about a tick afterwards, and the next tick cannot wait for the buffer
  to come back. The extension's next Run re-syncs the two.
- **Runs from a drag are coalesced.** `KnobRuns` is one thread with a slot, not
  a queue: values that arrive while a Run is in flight replace each other, so
  letting go of the slider does not leave a backlog of Runs for values nobody
  is looking at. It also keeps the Run off the panel's lock, which a handler
  holds while it runs (panel.md) — a joint that hangs at some value would
  otherwise freeze the whole panel for the length of the leash.
- **The edit is an ordinary edit.** It lands in the undo stack, dirties the
  buffer, and schedules a Run like any keystroke — one or two redundant Runs
  per drag, after you let go.
- **A drag is one undo step.** Ticks less than 500 ms apart join the step the
  first one opened, and the step is closed 500 ms after the last, by
  rewriting that tick's text over itself (VS Code places an undo stop only
  alongside an edit). Holding the slider still for longer than that splits
  the drag in two. A module that is not visible in an editor gets one undo
  entry per tick, as there is no editor to place undo stops in.
- **Columns cross the wire in UTF-16 code units**, which is how VS Code
  counts them; Python counts characters, and the two differ by one for every
  emoji before the value on its line.

## Debugging it

The cursor channel and the Knob's own state are both visible without VS Code:

```bash
# what the panel is currently offering
curl -s localhost:9001/joint-editor/panel | python -m json.tool

# turn it, and see the state that produced
curl -s -X POST localhost:9001/joint-editor/panel/event \
  -H 'Content-Type: application/json' -d '{"id":"knob","value":30}'
```

To drive the cursor itself you need the stdio protocol, which means talking to
`python -m joint_editor.server` directly — `{"id":1,"cmd":"cursor",
"module_path":…,"module_source":…,"fixture_path":…,"line":36}`, 1-based. Its answer names the
variable it found, or `null`.

In VS Code, the "Joint Editor" output channel logs every cursor report and
every Run, including the ones a drag caused.

## Known gaps

- **A Knob is found by line**, so two assignments on one line are resolved by
  taking the first one that has a control at all.
- **Nothing marks a Knob in the editor.** The slider appears in the viewport,
  and if you are not looking at the viewport, nothing tells you the value under
  your cursor is draggable.
- **The range heuristic is a guess.** `0..2×` is wrong for anything whose
  useful range is not near its current value — an angle at 5°, a count at 1.
  The comment is the fix, and there is no diagnostic pointing you at it.
- **No step of its own.** `# [0..90]` cannot say "in fives"; Strata Nova's
  syntax has no step, and this follows it.
