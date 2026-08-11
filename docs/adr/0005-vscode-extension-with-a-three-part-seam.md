# The workbench is a VS Code extension, split into three replaceable parts

The workbench needs a code editor with completion, go-to-definition into `compas_timber`, linting, and the developer's own keybindings — and it needs to run against the developer's working copy of the library, since roughly half of new joints are co-developed with the `fabrication` layer. Embedding an editor in a browser app means rebuilding Pylance badly and inventing an interpreter-selection mechanism. VS Code supplies both, so the workbench ships as an extension: the source file is an ordinary file in the developer's checkout, and the viewport is a webview beside it.

This also deletes the two-editor problem rather than solving it — there is exactly one editor — and makes untrusted-code sandboxing a non-issue, since running your own code on your own machine is what an editor already does.

To keep a hosted browser version reachable later, nothing is allowed to be VS Code-shaped except the host:

- **`joint_editor` (Python package + CLI)** — owns Workers and Runs, speaks a documented protocol, testable and runnable with no VS Code present.
- **Webview** — a viewer app that knows nothing about VS Code. See ADR-0010: this is `compas_threejs_ts`, hosted rather than written, reached over a local WebSocket.
- **Extension (TypeScript)** — a thin host: spawns the Python process, owns the document, pumps messages, publishes diagnostics.

A hosted version is then a transport swap, not a rewrite.

## Consequences

- Error presentation becomes VS Code's (squiggles, Problems panel) rather than ours to design.
- No visualization work is saved; the webview is the same React + three.js app either way.
- CI over a webview is harder than CI over a web page.
- The eventual no-code layer targets contributors who already use VS Code, and generates a Joint Module for hand-editing. It is not aimed at non-programmers.
