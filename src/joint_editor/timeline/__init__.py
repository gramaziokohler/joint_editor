"""The timeline: a joint made of steps, written out as a Joint Module (ADR-0020).

The beginner's way into the same file the rest of Joint Editor is about. A
**design** (`design`) is plain data - parameters and a list of steps - and
`codegen.generate` writes it as an ordinary `Joint` subclass. The design itself
is kept in the module's Fixture file (ADR-0024), and can write the module again
for as long as nobody else has written in it.

`catalogue`, `codegen`, `design`, `display`, `expressions`, `files`, `runtime`
and `templates` come from `compas_threejs_joints`, the Joint Designer this
grew out of. Joint Editor's own are:

- `source` - whether a module's text is still what its timeline wrote;
- `edits` - what each action in the timeline's panels does to a design;
- `view` - what the panels and the viewport show of it, computed in the Worker;
- `session` - which of it the bridge is showing now.
"""
