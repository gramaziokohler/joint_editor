The viewport's viewer: `compas_threejs_ts` as a library (`createViewer`), with
this tool's plugins, bundled together with three and vue by `esbuild.mjs` from
`extension/webview/`. `index.js` and `index.css` are build output.

`compas_threejs_ts` is vendored as `webview/compas-threejs-ts-pr41-3acfd82.tgz`:
`npm pack` of compas-dev/compas_threejs_ts PR #41 (`feature/plugins`, viewer
plugins) at 3acfd82, unmerged at the time. Once it is released, depend on the
release instead. To rebuild the tarball: `npm ci && npm run build:library &&
npm pack` in a checkout of that commit. Licenses in `licenses/` (MIT); three's
and vue's are kept at the end of `index.js`.
