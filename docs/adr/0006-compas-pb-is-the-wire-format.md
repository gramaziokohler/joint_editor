# `compas_pb` is the wire format; the Run envelope is defined by `joint_editor`

Measured payloads are tiny — the heaviest joint benchmarked, TDovetail on two beams, tessellates to 98 vertices and 56 faces, about 4.9 KB of naive JSON serialized in 0.05 ms. On size alone `compas.json_dumps` would win outright. We use `compas_pb` anyway, as a deliberate strategic choice: it is the intended wire format across this ecosystem, its TypeScript target exists (`compas_threejs_ts`), and this tool is a useful first real consumer to drive it. That makes `compas_pb`'s schema coverage part of this project's critical path, which is accepted rather than incidental.

Everything the viewport draws is already covered — `MeshData`, `FrameData`, `PlaneData`, `PolyhedronData`, `LineData`, `PointData`, `BoxData`. There is no `Brep` message and none is needed: three.js renders triangles, so Breps are tessellated in the Worker.

Two placement rules follow. The **Run envelope** — per-beam liveness, attached errors, the flattened processing parameter table — is workbench vocabulary and lives in `joint_editor`'s own `.proto`, importing `compas_pb`'s geometry messages. Nothing in `compas_timber` has a notion of a Live or Stale beam. And `compas_timber/proto/` (today an empty placeholder) is left for a proper library-wide wire format for `Beam`, `Joint`, and `TimberModel`; the workbench must not block on it. `BTLxProcessing` parameters are therefore flattened to strings and floats for now, and promoted to real messages only once the tool has shown which fields developers actually read.

The TypeScript decoder is real and published: `@gramaziokohler/compas-pb-ts` on npm, consumed by `compas_threejs_ts` alongside `@bufbuild/protobuf`.

## Consequences

- The workbench depends on `compas_threejs_ts` keeping pace with the messages it needs. See ADR-0009 for what to do when it does not.
- Wire frames are opaque to inspection; debugging the protocol needs a decode step that `json_dumps` would have given free.
