The viewport's viewer: `compas_threejs_ts` as a library (`createViewer`), with
this tool's plugins, bundled together with three and vue by `esbuild.mjs` from
`extension/webview/`. `index.js` and `index.css` are build output.

`compas_threejs_ts` is the released `@compas-dev/compas-threejs-ts` from npm
(2.x, the first with viewer plugins), a devDependency in `package.json`.
Licenses in `licenses/` (MIT); three's
and vue's are kept at the end of `index.js`.
