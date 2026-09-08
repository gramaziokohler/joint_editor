# Probes: seeing a value the source cannot state

Put the cursor on a variable holding a frame and that frame appears in the
viewport. Put it on one holding a number and the number appears in the Panel.
Nothing is added to your file, and both go away when you look somewhere else.
The *why* is
[ADR-0014](adr/0014-the-cursor-probes-a-value-only-the-run-knows.md); this is
the working guide.

A Probe is the other half of [knobs.md](knobs.md). One cursor, one question —
"which variable am I on" — and two answers:

| the line | what you get |
|---|---|
| `setback = 12.0` | a **Knob**: a slider, and dragging it rewrites the number |
| `face = self.cross_beam.ref_sides[i]` | a **Probe**: the frame, drawn in the viewport |
| `count = len(self.elements)` | a **Probe**: `2`, read out in the Panel |

The split is whether the source states the value. A literal does, so it gets
the better answer — a control you can turn. Anything else only the Run knows.

## Using one

Nothing to install and nothing to write. Move the cursor onto the line:

```python
def add_features(self):
    incidence = beam_ref_side_incidence(self.main_beam, self.cross_beam)  # a dict, read out
    facing_index = min(incidence, key=lambda i: incidence[i])             # an int, read out
    face = self.cross_beam.ref_sides[facing_index]                        # a Frame, drawn
```

A probed value that is a Drawable is drawn exactly as `debug.show()` would
draw it — same colour, same label, and a `Frame` or a `Plane` as a square
patch at its own origin. Anything else is reported in the Panel as its
`repr`, cut to one line.

## What the Panel says

The readout is labelled with the variable and says one of four things:

| | meaning |
|---|---|
| `waiting for a Run` | the cursor just landed; the Run that observes it is milliseconds away |
| `Frame(point=Point(x=0.0, …))` | observed once. Toned as drawn when it also went to the viewport |
| `3 values · 61.0` | the line ran three times — a probed line inside a loop, in call order |
| `not reached this Run` | the line did not run at all: a branch not taken, or source that has moved on |

That last one is the reason the readout exists rather than the viewport
being left to speak for itself. "Nothing appeared" otherwise has two
readings, and *your code never got there* is much more often the useful one
than *that value is not geometry*.

## What gets a Probe

Any assignment of a non-literal to a single dotted name, at any nesting
level — the same rule a Knob uses, minus the literal:

```python
face = self.cross_beam.ref_sides[i]     # a local in add_features()
self.plane = self.compute_plane()       # an attribute in __init__
self.setback += offset                  # what it becomes, not the increment
face = compute(                         # a value spread over several lines,
    self.main_beam,                     # which a Knob cannot have, since a
)                                       # Knob rewrites one line in place
```

An **attribute is read back** after the assignment rather than captured from
it, so a `__setattr__` or a property setter gets the last word — what you see
is what the joint goes on to use.

Nothing else is, and each exclusion is deliberate:

| | why not |
|---|---|
| `depth = 12.0`, `name = "cross_beam"` | the source already says what it holds. A number gets a Knob; a string gets nothing until some `Control` claims a `str` |
| `a = b = compute()`, `a, b = compute()` | "the variable at the cursor" has no answer |
| `config["depth"] = compute()` | the key is an expression of its own, with no stable identity between two keystrokes |
| `self.cutting_plane` where it is *used* | not an assignment. Evaluating it would re-run it — in the starter module that means `self.setback += 5` a second time, drawing a plane the Run never used |
| a value inside a comprehension | it binds nothing a statement can follow |

Source that does not parse has no Probes, same as it has no Knobs.

## What it costs

**A cursor move can cause a Run.** Only when the Probe actually changes —
moving within a line, or between two lines that have no Probe, changes
nothing to draw. The Run is coalesced the same way a drag's Runs are, so
scrolling the caret down a file runs once, at wherever it stopped.

**A Run's program is not quite your file.** `joint_editor.probes.instrument`
inserts one call after the probed assignment, in the tree rather than in the
text, so every other line keeps the number it had and the geometry is
identical. It changes no value — but it is the one place this tool runs
something other than exactly what is on screen.

**A sequence is capped** at `PROBE_LIMIT` (32). A probed line inside a
mesh-building loop is tens of thousands of values, each of which would be
pickled out of the Worker and drawn; the readout says `32+ values` when it
has hit the cap rather than claiming that was all of them.

## Probe or `debug.show()`?

Both put geometry in the viewport, and neither replaces the other.

Reach for a **Probe** when you are reading the code and want to see what a
line produced. It is free, it needs no edit, and it is gone when you move on.

Reach for **`debug.show()`** ([ADR-0003](adr/0003-debug-channel-is-a-real-package.md))
when the mark should outlive your cursor: an expression that is never bound
to a name, one iteration of a loop while you read another, two things at
once, or a mark you want to keep while you look elsewhere in the file. It
ships with the module, which is the point — the exported file is the file
that was tested.

## Debugging it

The Probe is visible in the same panel state a Knob is:

```bash
curl -s localhost:9001/joint-editor/panel | python -m json.tool
```

The `probe` element is present only while the cursor is on one. Driving the
cursor itself means the stdio protocol — `{"id":1,"cmd":"cursor",
"module_path":…,"module_source":…,"line":104}` — whose answer now carries
both `knob` and `probe`, at most one of which is ever set.

## Known gaps

- **Nothing marks a probed variable in the editor.** Same gap a Knob has: the
  readout is in the viewport, and if you are not looking at it, nothing tells
  you the line under your cursor has anything to show.
- **A Probe on a line that runs before the joint does is observed but not
  pushed.** A module-level constant is observed while the classes are being
  defined; if the module then fails to load, that observation is lost with the
  rest of the Run.
- **The `repr` is the whole readout.** A `Frame`'s is long and mostly
  punctuation, and it is cut at 200 characters rather than summarised.
- **A probed value in a loop shows only the first.** The count tells you there
  were more; nothing steps through them.
- **A COMPAS `Data` that is not geometry is "drawn" and shows nothing.** The
  test for drawability is `isinstance(value, Data)` — the same one
  `debug.show()` uses — so `cut = JackRafterCut.from_plane_and_beam(...)` is
  sent to the viewport, crosses the wire happily, and puts nothing on screen
  but a label. A Probe makes this much easier to land on by accident than a
  `debug.show()` ever was, since standing on the line is the whole gesture.
