# Python runs on a server, not in the browser

A browser-native tool invites an in-browser Python runtime (Pyodide), which would remove the server entirely. This is not available to us: `compas_timber` depends on `compas_brep`, which resolves its backend at runtime to either Rhino or OCC, and has no pure-Python fallback. Outside Rhino that means OCP — a large native binary with no WASM build. Every Run therefore executes in a server-side Worker process, and the browser is a client.

## Consequences

- Multi-user deployment means running untrusted Python server-side; single-user local deployment does not.
- Latency is a network round-trip on top of the ~25 ms Run, rather than zero.
