# The cursor probes a value only the Run knows

ADR-0013 gave the caret a meaning: put it on a number and a control for that number appears, because "I am looking at this value" is a gesture developers already make and no declaration can improve on. It gave that meaning to exactly one kind of value — a literal — because `find_knob` is a pure function of source text and `ast.literal_eval` is the whole of how it learns what a variable holds.

The values this tool is actually about are not literals. `face = self.cross_beam.ref_sides[facing_index]` holds the frame the entire joint turns on, and standing on it today does nothing at all. Seeing that frame means editing the file — adding a `debug.show(face, "face")` (ADR-0003), running, and deleting it afterwards — which is three deliberate acts for a glance.

This records the answer: the caret keeps its one meaning, and the Run supplies what the source cannot.

## Decision

**The cursor picks a Probe** — the target name of the assignment it is in, when nothing in `CONTROLS` claims a literal there. The rule for *which* assignment is the one `assignments_at` already implements, unchanged: single dotted target, any nesting level, tightest span first. A Knob and a Probe are the two outcomes of one question, and every line has at most one of them.

**The Run observes it.** The Probe's name is captured where the assignment binds it, by an `ast.Expr` inserted into the module's tree immediately after that statement and compiled with it. What comes back is a value, and what a value is decides where it goes: a Drawable becomes a `DebugMark` and reaches the viewport through the channel `debug.show()` already uses, and anything else becomes a `Readout` in the Panel showing its `repr`.

**A Probe is observed, never re-evaluated.** The injected node reads the name the statement just bound. It does not re-execute the right-hand side, and it does not evaluate whatever expression the caret happens to be sitting inside.

**A Probe change is a reason to Run.** Moving the caret onto a line, and off it, are both edits to what the viewport should be showing.

**Nothing about the file changes.** No literal is rewritten, no edit reaches the buffer, and the geometry is the geometry the file on disk produces. This is the half of ADR-0013 that does not carry over, and it is the reason a Probe needs no commit step, no undo entry, and no way to lose anything by looking away.

## Why a tree and not a text splice

The obvious injection is textual — append `; debug.show(face, "face")` to the line. It fails twice. A trailing comment already owns the end of that line, and `depth = 12.0  # 0..40` is a line this tool specifically expects to exist (ADR-0013). And inserting a *statement* instead shifts every line number after it, so the Run's diagnostics point one line off from the buffer that produced them — in a tool whose live loop is diagnostics.

Injecting into the tree has neither problem. Every original node keeps the position `ast` gave it, the inserted node borrows the lineno of the statement it follows, and `compile()` takes a `Module` as readily as a string. The cost is that `joint_editor.loader` stops being "compile this text" and starts being "compile this program", which is a smaller thing to give up than correct line numbers.

## Why the bound name and not the expression at the cursor

The more general feature is tempting: put the caret on `self.cutting_plane` anywhere it appears and draw it. It cannot be done safely. `cutting_plane` in the starter module contains `self.setback += 5`; evaluating it to see what it returns would run that increment a second time and draw a plane the Run never used. Nothing static distinguishes a property that computes from one that returns, so the general version is a feature that silently corrupts an unknowable subset of Joint Modules.

Observing a name the program itself just bound has no such subset. The value drawn is the value the joint went on to use, by construction.

## Why this does not replace `debug.show()`

A Probe is bound to where the caret is, and that is its whole value and its whole limit. It cannot mark an expression that is never named, cannot mark one iteration of a loop while you read another, cannot show two things at once, and vanishes the moment you look somewhere else. `debug.show()` does all of those, and ADR-0003's reason for it being a real importable package — the exported file is byte-identical to the file that was tested — is untouched by anything here.

The two are the deliberate mark and the glance. Neither is the other's successor.

## Consequences

- **A Run's source is no longer the buffer's source.** ADR-0002's purity holds — a Run is still a pure function of (program, Fixture) and still remembers nothing — but "the program" now has a node in it the developer did not write. It is an observation with no effect on any value, and it is the first time this tool has run something other than exactly what is on screen.
- **A Probe does not go through the `debug` package.** Its observer is bound into the module's own globals before the module executes, rather than reached through the context variable `debug.listen()` sets. That is what lets a Probe sit on a module constant or on a line in `__init__` — both of which run outside the window `debug.listen()` wraps, which is `process_joinery()` and nothing else. The cost is a second path into the same collector; the alternative was widening that window, which changes what `debug.show()` does and is not this decision to make. A `debug.show()` in `__init__` is still silently dropped, and is still a bug.
- **Moving the caret costs a Run.** Cheap against a warm Worker (single-digit ms) and coalesced by `KnobRuns` like a drag, but the cadence rule "a Run happens when the source changes" now has a second clause.
- **A Probe on a line in a loop yields a sequence**, exactly as a twice-emitted label does (CONTEXT.md), and a Probe on a branch not taken yields nothing. Both are already what a missing Debug Mark means, so neither needs a new rule — but "nothing appeared" now has two readings, and only one of them is "that value is not geometry". The Panel says which: a Run that never reached the line says so in words. The sequence is capped, because a probed line inside a mesh-building loop is tens of thousands of values, each of which would be pickled out of the Worker and drawn.
- **`debug.value()` arrives early, and sideways.** Standing on `facing_index` reports `2` in the Panel. That is the Debug Value strip v1-scope.md deferred, delivered for named variables only, without the `debug` package growing a call.
- **The `CONTROLS` registry stops being the whole story.** A kind is still a `Control` subclass keyed by a Python type, but there are now two ways a value reaches one: `literal_eval` at the caret, and a Run observing it. A future `Toggle` for a `bool` should work from either.
