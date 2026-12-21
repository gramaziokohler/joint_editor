# A timeline is kept in its Fixture file

A generated module ended in `JOINT_DESIGN` (ADR-0020), a literal often as long as the joint itself. The module is what a developer drops into a package, and nothing there ever reads it.

ADR-0023 considered moving it out and kept it, for two reasons: the module would stop being a timeline without the file beside it, and each edit would change two files that VS Code undoes separately. The first is accepted here. The second is dealt with.

## Decision

**The design is the `timeline` of the module's Fixture file.** The module is only the joint. A new timeline is two files, and its Fixture file holds no beams until it has some of its own, so it still follows its topology from one Stock Fixture to another.

**The module still decides whether it is a timeline**, by being what the design generates. That comparison is as it was; only where the design is read from changed.

**An undo in the editor takes the design back too.** The bridge remembers which design it wrote each text from. When the text goes back to one of those and the Fixture file did not change, the earlier design is put back in it. When the Fixture file did change, somebody else changed it - a checkout, a hand edit - and it is not written over: the timeline is locked until the two agree.

**An older module is still a timeline.** Its own `JOINT_DESIGN` counts before the Fixture file's, and the first edit on the timeline moves it.

## Consequences

- Amends ADR-0020 and ADR-0023. An earlier Joint Editor shows such a module as code.
- A module moved, renamed or copied without its Fixture file is hand-written code. Its steps can't be had back from it.
- The design is saved with every edit, and the module when the developer saves it. If VS Code is closed without saving, the design is ahead of the module, and the timeline opens locked. Dropping the changes in the code then brings the later design back.
- The bridge remembers texts only for as long as it runs. An undo past that locks the timeline.
- An edit that does not show in the code, such as rolling the timeline back, no longer changes the module. Only the timeline's own Undo takes it back.
