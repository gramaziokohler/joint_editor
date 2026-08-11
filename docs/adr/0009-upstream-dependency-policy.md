# Track released COMPAS dependencies; fall back to `main`, then escalate

`joint_editor` sits downstream of four packages maintained by the same group — `compas_timber`, `compas_brep`, `compas_pb`, and `compas_threejs` / `compas_threejs_ts`. Several of them are moving fast, and this tool is deliberately an early consumer of `compas_pb`'s wire format (ADR-0006), so gaps are expected rather than exceptional.

The policy, in order:

1. **Depend on the latest release** of `compas_pb`, `compas_brep`, and `compas_timber`.
2. **If something is missing or broken there, try the corresponding `main` branch.** A dependency pinned to `main` is a temporary state that carries a note saying what it is waiting for.
3. **If `main` does not have it either, stop and raise it with Chen**, who will add or fix it upstream.

The rule that matters is the third one: **do not work around an upstream gap inside `joint_editor`.** Shimming, vendoring, or monkey-patching a missing serializer or a missing geometry query would hide exactly the feedback this project is meant to generate for the packages beneath it. Being blocked is a useful signal here, not a failure.

## Open upstream items

None of these block v1. They are recorded so that hitting one is recognised rather than rediscovered.

- `compas_threejs_ts` hardcodes `ws://127.0.0.1:9001` in `src/communications/communication.ts`. The realistic collision is not two workbenches — it is using `compas_threejs` for other work at the same time, or a stale server surviving a crashed session. Since the server accepts many Remotes, the workbench should connect to a live server on that port rather than spawn a second one, which handles the stale case correctly anyway. A configurable port is a convenience, not a prerequisite.
- `compas_threejs_ts` is `"private": true` at version `0.0.0` and is not published to npm; its framework-agnostic parts — `src/viewer` and `src/conversions` — are not consumable as a dependency. Irrelevant while the viewport is a browser window served by `compas_threejs`'s own vendored bundle. It becomes real only if the frontend is ever embedded or customised.
- `compas_timber` has no `compas_pb` serializers; `src/compas_timber/proto/` is an empty placeholder. Not blocking, since the workbench sends drawables rather than domain objects (ADR-0006).
