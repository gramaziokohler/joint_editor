# The timeline is a file that generates, and reads itself back

Writing a joint takes Python and `compas_timber`'s vocabulary at once. The Joint Designer took another way in: a timeline of steps - a plane, a cut, a lap - each with a form, which writes the `Joint` subclass. It was an application of its own, and a joint that outgrew it left for an editor and never came back.

ADR-0008 says how no-code and this tool go together: code is generated once and never read back, since reading arbitrary Python back is a losing game. That still holds. What it ruled out with it is a file that says what it was generated *from*.

## Decision

**A timeline is a Joint Module that ends in `JOINT_DESIGN`**, the steps it was generated from, as a literal. The file is the only copy: there is no project file and no state in the bridge. An action in the viewport's panels reads the design out of the text, changes it, generates the module again and rewrites the lines that differ, as one ordinary edit that VS Code can undo.

**The file decides which way of working it is in**, and never by a flag. It is compared with what its own `JOINT_DESIGN` generates, as a syntax tree plus its comments:

- the same: the timeline is open, and edits it;
- different: somebody wrote in it, and their code wins. It Runs like any Joint Module, and the timeline is locked;
- no `JOINT_DESIGN`: hand-written, as ever.

So a formatter does not lock a timeline, and undoing a hand edit unlocks it. **Going back is offered, and says what it costs**: the module is generated again from the design, without the hand edits. They are not merged, and not read. That is ADR-0008, kept.

On a timeline the Knob and the Panel's parameters are left out, because the timeline's own panels edit the same numbers without locking it. The Probe's card is hidden with them. Beams are drawn in a colour per role, since its steps speak of roles.

## Consequences

- Amends ADR-0008: generation may run again for as long as nobody has written in the file. Nothing ever parses what a developer wrote.
- An edit that would not read back - a class called `my joint` - is refused with a reason, since writing it out would lose the timeline with it.
- The generated code is part of the contract. Changing what a step generates locks the timelines already written, unless the old wording is recognised, as the Joint Designer's header is.
- `joint_editor/timeline/` holds the Joint Designer's step catalogue, code generator and templates as they were, apart from names. Its fastener designer, its trials over a parameter's range and its layers are not here.
- The set of Fixtures found two templates wanting on its first day: the tenon fails on a sloped beam, and the pegged tenon on that and at 90° and 60°. They are left as they are for now; the list shows it.
