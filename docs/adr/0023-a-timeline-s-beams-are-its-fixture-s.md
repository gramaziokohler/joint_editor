# A timeline's beams are its Fixture's

`JOINT_DESIGN` (ADR-0020) came with the Joint Designer's test beams: centrelines and sections, in the module, next to the steps. Joint Editor already keeps beams somewhere, in the Fixture (ADR-0011), and draws and tries a timeline on those. So a generated module carried a second set that was mostly ignored. It only counted for joints of three beams or more, which have no Stock Fixture, and for files whose beams were not a template's.

## Decision

**`JOINT_DESIGN` says nothing about where beams are or how big they are.** It keeps the steps, the parameters, the roles, and which beam each one's reference side faces, since the code depends on that. The beams are those of the module's Fixture file, or a Stock Fixture where it has none (ADR-0015). A new timeline is still one file: with beams of its own from the start, it would stay on a T when its topology is changed to L.

**The steps stay in the module.** Moving all of `JOINT_DESIGN` out was considered. The module would stop being a timeline without the file beside it, and each edit would have to change two files that VS Code undoes separately.

**A Fixture with fewer beams than the timeline has roles is made up** with mirrors of its first beam, from the other side of the joint. A joint of three beams or more without Fixtures of its own is tried on the stock ones for two. Adding or removing a beam changes the module's own Fixtures with it. One that has Role Bindings is left alone, as it says itself which beam is whose.

**An older file is still a timeline.** Its design is left out of the comparison with what it generates. Its beams are offered as "As drawn", and the first edit on the timeline, which writes the module without them, puts them in the Fixture file.

## Consequences

- Amends ADR-0020: the design's version is 2. An earlier Joint Editor shows such a module as code.
- Undo in the text editor does not undo the Fixture file. A beam too many there does no harm on a timeline, and one too few is made up.
- Undo on the timeline brings a removed beam back where it was, for as long as the bridge runs.
