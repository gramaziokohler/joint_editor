# Track released COMPAS dependencies; fall back to `main`, then escalate

`joint_editor` sits downstream of four packages maintained by the same group — `compas_timber`, `compas_brep`, `compas_pb`, and `compas_threejs` / `compas_threejs_ts`. Several of them are moving fast, and this tool is deliberately an early consumer of `compas_pb`'s wire format (ADR-0006), so gaps are expected rather than exceptional.

The policy, in order:

1. **Depend on the latest release** of `compas_pb`, `compas_brep`, `compas_timber`, and `compas_threejs`.
2. **If something is missing or broken there, try the corresponding `main` branch.** A dependency pinned to `main` is a temporary state that carries a note saying what it is waiting for.
3. **If `main` does not have it either, stop and raise it with Chen**, who will add or fix it upstream.

The rule that matters is the third one: **do not work around an upstream gap inside `joint_editor`.** Shimming, vendoring, or monkey-patching a missing serializer or a missing geometry query would hide exactly the feedback this project is meant to generate for the packages beneath it. Being blocked is a useful signal here, not a failure.

## Open upstream items

None of these block v1. They are recorded so that hitting one is recognised rather than rediscovered.

- **The viewport's viewer is an unmerged PR.** Moving beams out of the way and resetting them is a plugin of ours (`extension/webview/arrange.ts`), on the plugin API of compas-dev/compas_threejs_ts PR #41 (`feature/plugins`), vendored as a packed tarball of 3acfd82. Depend on the release that carries it once there is one; see `extension/media/viewer/README.md`.

- `compas_threejs_ts` hardcodes `ws://127.0.0.1:9001` in `src/communications/communication.ts`. The realistic collision is not two workbenches — it is using `compas_threejs` for other work at the same time, or a stale server surviving a crashed session. Since the server accepts many Remotes, the workbench should connect to a live server on that port rather than spawn a second one, which handles the stale case correctly anyway. A configurable port is a convenience, not a prerequisite.
- `compas_threejs_ts` is `"private": true` at version `0.0.0` and is not published to npm; its framework-agnostic parts — `src/viewer` and `src/conversions` — are not consumable as a dependency. Irrelevant while the viewport is a browser window served by `compas_threejs`'s own vendored bundle. It becomes real only if the frontend is ever embedded or customised.
- `compas_timber` has no `compas_pb` serializers; `src/compas_timber/proto/` is an empty placeholder. Not blocking, since the workbench sends drawables rather than domain objects (ADR-0006).

- **No scene message can be sent from a `Remote` — every camera setting raises `TypeError`.** `Workspace._send_scene_message` calls `self.app.outbox.send_dict(..., obj_id=...)`, and the two outboxes disagree on that signature: the in-process `Outbox.send_dict` takes `obj_id`, but `RemoteOutbox.send_dict` (`viewer/remote.py`) is `(self, message, *, workspace_id="main")` and rejects it. Geometry is unaffected — it goes through `send_bytes`, which both accept — so the failure is confined to `camera_fov` / `camera_position` / `camera_target` / `camera_view` / `camera_zoom`, `background_color`, and `camera_damping`.

  This lands squarely on `Viewport.frame_camera`, which sets three of them on the first push. It only bites the attach path (`spawned=False`), which is the path this project prefers by design (see the port item above), and it is not caught anywhere: the `TypeError` propagates out of `Bridge.handle_run`.

  Present in `1.0.1` and in `main` at time of writing, and identical in the git commit this project was pinned to before the release — so it is a long-standing gap, not a release regression. Per this ADR it is not worked around here: `RemoteOutbox.send_dict` needs to accept and forward `obj_id` like its in-process counterpart.

- **The viewer's camera has hardcoded clipping planes, and a model in millimetres does not fit between them.** The vendored frontend bundle (`compas_threejs/viewer/frontend/assets/index.js`) constructs its camera as `PerspectiveCamera(60, aspect, 0.1, 1000)`. Near and far are baked in: `Workspace._send_scene_message` is generic, but the frontend only handles `camera_fov`, `camera_position`, `camera_target`, `camera_view`, and `camera_zoom`, so neither plane can be set from Python.

  This is not a tuning problem. Framing a bounding sphere of radius `r` puts the camera at `r / sin(fov/2)`, which is always at least `r`, so the far side of the model sits at `2r` or beyond. A Fixture-sized model — a 1 m beam, `r ≈ 585` — therefore lands past the 1000 unit far plane at *every* field of view. The symptom is beams clipping partially or entirely depending on camera orientation, position, and zoom, which reads as a rendering glitch rather than a frustum.

  What this project wants upstream is `camera_near` and `camera_far` as scene messages, so a viewport can hold a model in whatever units it is handed.

  **Meanwhile `joint_editor` works around it**, which this ADR otherwise forbids: `VIEWER_SCALE` in `joint_editor.viewport` scales everything crossing into the viewer from millimetres to metres. The justification is that this is expressing our model in the viewer's own terms (ADR-0010) at the one boundary built for it, not shimming a missing capability — no upstream behaviour is being reimplemented, and a Run's own geometry is untouched. It is still a workaround, and it should be deleted once the planes are settable: the scale and its two regression tests in `tests/test_viewport.py` exist only because of this gap.

- **A consumer can replace the viewer's frontend, but cannot tell it which stock UI to leave out.** `App(frontend_dir=...)`, `add_static_mount`, and `add_route` are all documented extension points, and together they are enough to serve our own build of the bundled frontend with a stylesheet and a script injected into it (`joint_editor.frontend`). That covers *adding* UI. It does not cover removing any, because the frontend exposes no setting, URL parameter (only `ws_host`, `ws_port`, `workspace` are read) or scene message for its own controls - and the six `compas_threejs.ui` widget types are additive only.

  **Meanwhile `joint_editor` works around it**, which this ADR otherwise forbids: `overlay/overlay.css` hides the view-saving control, the display-tools group and the theme indicator by selecting the class names they happen to carry in the minified bundle. Unlike `VIEWER_SCALE` this has no principled justification - it is coupling to a build artifact, it will break silently on an upgrade (the control simply reappears), and no test can catch it. It is contained to one stylesheet, gated behind an `html.je-chrome-hidden` class, and defeatable per-load with `?je_stock_ui=1` so the stock viewer stays reachable as the A/B control. The bridge's `--stock-frontend` flag turns the whole thing off.

  What this project wants upstream is a way for a consumer to declare which stock controls it wants - a scene message, or an `App` setting, so that a viewport embedded in another tool can present only that tool's own affordances. Until then the overlay itself is fine; the hiding is the part on loan.

- **`compas_threejs.ui` has no output element, and its elements cannot be updated or removed.** Its six widget types are all inputs, the frontend appends them to its own bar with `++componentId` and never revisits them, and the type list is closed (validated against a fixed set). So the one thing this project most needs to say in the viewport - whether what you are looking at is Live or Stale - has no expression there at all.

  **This one is not worked around**, and needs no dispensation: ADR-0012 builds the tool's own panel on the *sanctioned* seams above rather than shimming a missing capability, and leaves `compas_threejs.ui` untouched for anything that fits it.

  What this project wants upstream is a readout/label element, and update-in-place for an element already added. Both are additions to the existing UI list rather than changes to it, and either would let a consumer keep more of its UI in the viewer's own bar.

- **A click in the viewer selects whichever line is nearest, not the beam under the cursor.** The picker (`compas_threejs_ts`, `src/viewer/object_picker.ts`; the same code in the bundle `compas_threejs` 1.0.1 ships) raycasts with three.js's default `Line` and `Points` thresholds of 1 world unit. Our scene is in metres (see the clipping-planes item above), so 1 unit is the size of the whole model, and every click lands on one of the 18 reference-side axis lines a beam carries. That line is what gets highlighted, it is too thin to see, and the beam itself never is - which reads as "beams cannot be selected". Confirmed on 2026-10-07 by setting both thresholds to 0.005 in a live page: the click then highlights the beam.

  What this project wants upstream is a threshold that does not depend on the scene's units - a few pixels, converted at the picked distance - or one settable from Python. **Not worked around here**: the threshold is reachable only through the bundle's internals, and the clean alternative, not drawing reference sides as `Line`s, would still leave every `Line` Debug Mark stealing clicks.

- **A tag can be hidden but not removed.** `remove_object` takes geometry out of the scene and out of the state replayed to every page that connects; tags have only `hide_tag`. So the viewport removes the geometry each Run replaces but must leave its tags hidden, and they still accumulate - a Run per keystroke, a dozen tags per Run. What this project wants upstream is `remove_tag`.

- **`Remote` raises on `Workspace`'s own messages.** `compas_threejs` 1.0.1's `RemoteOutbox` takes neither the `obj_id` nor the `remove_key` keyword that `Workspace` passes every outbox, and has no `forget`, so a `Remote` fails on its first camera message or removal. The extension's viewport depends on `Remote` (ADR-0017). **Worked around** in `joint_editor.viewport._RemoteOutbox`, which accepts and drops them - they only steer an in-process `App`'s persistence, which a `Remote` has none of. What this project wants upstream is a `RemoteOutbox` with `Outbox`'s signature.
