# A Joint Module runs without a Fixture of its own

Until now a `.py` file counted as a Joint Module only once a Fixture sat beside it under the paired name. A module without one was left alone, silently: no Run, no viewport, no message. That is indistinguishable from the extension being broken, and it is exactly what an installed extension looked like on a first try - opening a joint in `compas_timber` itself, where no Fixture exists, produced nothing at all. The F5 launch hid it, because the folder it opens ships one.

Installing the extension and opening a module that defines a joint has to be enough.

## Decision

The extension ships **Stock Fixtures**: one per topology, starting with L, T and X. A Fixture beside the module is an override for a situation the stock one does not describe, not a precondition.

- **What counts as a Joint Module** is whether it defines a `Joint` subclass, by ADR-0011's candidate rule (subclasses `Joint`, defined in this module). Decided on the Python side, by parsing rather than importing, so a module that does not currently import still counts, and without starting a Worker - opening an unrelated `.py` file must not cost one.
- **Which Fixture a Run uses**: the paired file, if there is one; otherwise the Stock Fixture for the selected class's `SUPPORTED_TOPOLOGY`. Read from the source where it is written as `SUPPORTED_TOPOLOGY = JointTopology.TOPO_*`, which is how every joint in `compas_timber` declares it, and from the loaded class otherwise.
- **Role Bindings** against a Stock Fixture are always guessed, by introspecting `__init__` as ADR-0011 already describes - a stock Fixture cannot know what the class under edit calls its beams.
- **A topology with no Stock Fixture** (I, Y, K, the plate topologies, `TOPO_UNKNOWN`) is said, as a diagnostic and in the Panel, with an offer to create a Fixture. Never silence.
- **Nothing is written that was not asked for.** A Sweep over a Stock Fixture's parameters is held by the bridge; it becomes a file beside the module only when the developer saves it as one.

## Consequences

- Amends ADR-0011: a Fixture is still declarative data bound to a class, but no longer necessarily a file beside its module. CONTEXT.md's **Fixture** and **Starter** entries change with it.
- The Starter's reason for existing - that a module and its Fixture cannot ship apart - no longer holds for the stock topologies. A Starter for one of those could be a module alone; it stays a pair for now, since the paired Fixture is also the module's test fixture.
- A Python process is needed before anything has Run, just to answer "is this a Joint Module". It has to be cheaper than the bridge, which brings up a Worker and the viewer server.
- `jointEditor.fixtureSuffix` still governs pairing, but stops gating whether anything happens at all.
