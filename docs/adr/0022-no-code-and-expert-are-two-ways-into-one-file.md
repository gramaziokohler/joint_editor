# No-code and expert are two ways into one file

ADR-0020 let the file decide how it is worked on: a timeline while its code is what its steps generate, locked once somebody has written in it. There was no way to ask for the code of a timeline - its Knob, Probe and Panel were off until an edit locked it - and any edit, one number included, could only be undone or thrown away to get the steps back.

## Decision

**The viewport has a switch, No-code and Expert.** No-code is the timeline. Expert treats the module as code, as if it had no timeline, and brings its text up. Nothing in the file says which is on. It is a way of looking, held per module for as long as the bridge runs, and the file still decides whether there is a timeline to go back to: a hand-written joint only has Expert, and writing in a timeline puts it in Expert by itself.

**Going back takes changed numbers along.** The code is still not read. Where it differs from what the steps generate only in its numbers, each number of the design that could be the one is changed, the module is generated again, and the change is kept if that brings the code closer. The design is taken only if in the end it generates exactly the code there is. Nothing is guessed: a number the design does not own, one outside its parameter's range, or a value written in two places and changed in one, finds no design.

**Anything else is asked about**, as before: keep the code and stay in Expert, or drop all the changes and go back. A new line, a comment or a type hint has no step it could become.

**Clicking a beam in No-code makes it the one new steps are for.** **+** then lists what can be done to a beam first, and the step's fields start out as they would with that beam in the usual one's place, measured from the other beam. It stays chosen until another is clicked or it is let go of, since a Run replaces every beam and the selection with it.

## Consequences

- Amends ADR-0020: hand edits that are only numbers are no longer lost. Undo on the timeline goes back to the numbers before.
- A template whose generated code writes a number a new way needs nothing here, since the search goes through the generator. A new kind of field that holds numbers does: only parameters, expressions and conditions are searched.
- In Expert, a generated joint's parameters have no sliders. They are untyped constructor arguments, which ADR-0011 leaves out of the Panel, and a Knob needs `name = 20` on a line of its own. Typing the number works and comes back.
- With a beam chosen, a double cut and a slot on a T still need a field picked before they work, as they do without one, and a drilling in the beam that ends at the joint needs a point on it.
