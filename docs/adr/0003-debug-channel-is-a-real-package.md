# The debug-draw channel is a real, importable package with a no-op fallback

A Joint Module can draw its own intermediate geometry — bisector planes, candidate frames — into the viewport. The call has to come from inside `add_features()`, so it appears in a file whose whole purpose is to be dropped unmodified into `compas_timber/connections/` or another installed package. We publish a tiny package providing it, where the draw calls are no-ops unless a Worker is listening.

Rejected: injecting `debug` as a pre-bound builtin (the module then only runs inside the workbench, and nothing in the source says so), and stripping the calls at export time (the exported file would no longer be the file that was tested).

## Consequences

- A second published package to maintain.
- Exported Joint Modules carry dead `debug.*` calls and an extra import, removable by hand before a PR.
- The exported file is byte-identical to the file that was tested.
