# The extension owns the viewport's socket and its webview

Installed, outside an F5 session, the viewport was not reliable. Three things stood between a Run and the screen, and each failed on some machine: the bridge brought up its own `compas_threejs` server on a fixed port (9001, which anything else could hold); the tab was VS Code's integrated browser or Simple Browser, which is not guaranteed to let a page hold a WebSocket to localhost; and the tab had to be re-pointed at a new URL every time the bridge restarted, because the page's socket never reconnects.

`vscode-compas-threejs` hosts the same viewer, and has none of these problems, because it does it the other way round. We follow it.

## Decision

- **The extension owns the WebSocket.** It listens on `127.0.0.1`, on a port the OS assigns, for the extension's lifetime. The bridge is given that port and attaches to it as a `compas_threejs.Remote` - the "attach" path `Viewport.connect` always had. A bridge restart is a new client, not a new server.
- **The viewport is a webview of the extension's own**, beside the editor, kept alive while hidden. Every binary frame the bridge pushes is relayed into it with `postMessage`, queued until the page says its viewer exists, and kept in a replay so a viewport opened late, or reopened, shows the current scene.
- **The viewer in it is `compas_threejs_ts` as a library** (`createViewer`), copied from `vscode-compas-threejs`'s `media/viewer` rather than derived from the installed `compas_threejs`. Same wire format (`compas_pb` 1.x); see that directory's README for how to update it.
- **The Panel's overlay (ADR-0012) loads into the same page**, from the one copy in the Python package. Its two HTTP requests become two bridge commands, `panel` and `panel_event`, which the webview relays over the bridge's stdio. The Panel itself is unchanged.

`joint-editor run` keeps the Python-served viewer, overlay and HTTP routes, so the package still runs with no VS Code present (ADR-0005).

## Consequences

- Supersedes the viewport half of ADR-0010's "the extension spawns that server; the webview loads the frontend and connects to it". `compas_threejs` is still the viewer; the extension, not the bridge, is now its server.
- `jointEditor.host` and `jointEditor.port` are gone, and so is the `browser` viewport location: an external browser cannot receive `postMessage`.
- The viewer bundle in the extension is a second copy, which can drift from the frontend `compas_threejs` ships. Updating it is a copy, done deliberately.
- The extension now has a runtime dependency (`ws`), so it is bundled with esbuild into one file.
- `compas_threejs` 1.0.1's `Remote` cannot send its own `Workspace`'s messages; `joint_editor.viewport` works around it (ADR-0009).
