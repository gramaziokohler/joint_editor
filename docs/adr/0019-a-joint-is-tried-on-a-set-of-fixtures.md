# A joint is tried on a set of Fixtures

One Stock Fixture per topology (ADR-0015) makes a joint show up. It does not show that the joint only works on those beams. A cut that is right at 90° and misses at 60° looks finished until somebody thinks to edit the JSON, and ADR-0007's answer - move the situation by hand and look - depends on them thinking of it.

## Decision

**Every stock topology comes with several Fixtures**, the ordinary situations a joint of that topology meets: square, two other angles, a sloped beam, and a thin beam on a thick one. Every one of them is Run each time the module changes; the viewport lists them with how each came out.

- **The joint is drawn on one of them**, the one picked in the viewport, and on the first until then. The pick is the window's, not the file's.
- **The module's own come first.** Its Fixture file may hold a list, `fixtures`, of named beams, beside or instead of the `beams` there was before. Role Bindings, parameters and the class choice stay the file's, so every Fixture in it is the same joint on other beams.
- **Stock ones can't be changed, only duplicated.** A duplicate is the module's own and goes into its Fixture file. The form for it speaks in an angle, a slope and sections. None of those is stored: they are read off the centrelines and written back as centrelines, so a Fixture stays the data ADR-0011 made it.
- **Green means that it ran.** The joint raised nothing, and every feature could be cut. Whether it is a good joint there is still judged by eye, so ADR-0007 stands: the list says where to look.
- **They Run in a Worker of their own**, one at a time, and are given up as soon as the source changes. A Fixture the joint hangs on must not cost the live loop its warm Worker.

## Consequences

- Amends ADR-0015: the Stock Fixtures are a set, and they stay on offer beside the module's own. The first is at 90°, where the T one used to be at about 60°.
- A second Worker process for as long as the bridge runs.
- A Joint Module whose Role Bindings name another number of beams than two is only tried on its own.
- Moving a beam in the viewport stays what it was: a way of looking, which changes neither the Fixture nor the joint.
