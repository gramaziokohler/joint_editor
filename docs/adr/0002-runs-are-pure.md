# A Run is a pure function of (Joint Module source, Scene)

Workers are kept warm because the first `import OCP` costs ~1.05 s while a full warm rebuild of a two-beam model — construct, `process_joinery()`, boolean the features, tessellate — costs 7–25 ms. A warm process is a tempting place to keep session state, notebook-style. We refuse: every Run gets a fresh module namespace and a freshly built `TimberModel`, and nothing survives between Runs.

The reason is crash recovery. OCC boolean operations on degenerate input segfault the interpreter rather than raising, and authoring new cutting geometry is precisely how degenerate input gets produced — so Worker death is routine, not exceptional. With pure Runs, a dead Worker costs one respawn and a replay; with session state it is data loss. Purity also rules out the stale-module-state class of hot-reload bug, where the viewport shows geometry from code that no longer exists.

## Consequences

- No cross-Run `print()` debugging or REPL alongside the editor.
- Expensive per-Run setup is paid every Run. At 25 ms, acceptable.
- Timeouts and hang-recovery are free: killing a Worker mid-Run is always safe.
