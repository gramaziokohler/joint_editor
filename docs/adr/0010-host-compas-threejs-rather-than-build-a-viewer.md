# The viewport is `compas_threejs`, hosted — and the webview is therefore Vue

The opening brief asked for React. The ecosystem's only viewer frontend, `compas_threejs_ts`, is Vue 3. We follow the ecosystem and write the webview in Vue.

The Vue coupling is in fact confined — `src/viewer` (21 files) and `src/conversions` (6 files) touch Vue nowhere, and only `src/components` is really a Vue application — so consuming just the engine from a React shell was possible. It was rejected because ADR-0006 already committed this project to converging on the ecosystem's wire format, at a cost that only makes sense as convergence; choosing a different frontend framework from the group's only viewer would undo that on the other side. React was a preference in the opening brief, not a load-bearing decision, and the cost of changing it is zero now and will not be later.

Hosting rather than rebuilding also means a large part of what was scoped as work already exists:

- `compas_threejs` is FastAPI + WebSocket, with Remote processes pushing `pb_dump_bts()` binary. The extension spawns that server; the webview loads the frontend and connects to it. A Worker is just another Remote.
- `src/compas_threejs/ui/` declares widgets **from Python** — `Slider(min, max, step, default_value, action=callback, label=...)`, `NumberField`, `Checkbox`, `SelectMenu`, `Button`. The Sweep slider and the Parameter Panel are a Worker calling these, not a UI we build. (Right about the split, wrong about the API: those six types are all inputs, cannot be updated or removed once added, and land where the frontend puts them — so ADR-0012 keeps the Python-declares/browser-draws split but carries it over our own overlay instead.)
- Picking, theming, transform controls, toolbar, and text tags come with it.

## Consequences

- Upstream improvements arrive as updates rather than merges, and our viewport is only as good as `compas_threejs`.
- We do not control the viewer's UI conventions; Drawable layer toggles and the ghosting treatment for Stale beams must be expressed in its terms, or contributed to it.
- Both blockers in ADR-0009's open items are now on this project's path, since we consume the frontend rather than fork it.
