# Agents explain in the viewport, through an MCP server

Status: proposed (19 Nov 2026)

A Joint Module is geometry, and the questions people ask a coding agent about it are geometric: which plane is this, which side faces the post, why does this cut miss. Today an agent can only answer in text. To explain why `Lap.from_plane_and_beam` raised "One of the planes does not intersect with the beam", it had to write a throwaway script that rebuilt the Fixture's beams, then report two angles in prose. One drawing — the rafter's reference edge, the plane lying along it, the post face the lap should have started from — would have said it at a glance, in the viewport the developer is already looking at.

Everything such a drawing needs already exists: the Run builds the Fixture's beams and the joint (ADR-0011, ADR-0015), `debug.show()` turns geometry into labelled marks (ADR-0003), and the extension owns the viewport (ADR-0017). What is missing is a way for an agent to reach them.

## Decision

**The extension serves an MCP server**, on `127.0.0.1` beside the viewport socket, for as long as a bridge is running. It registers it with VS Code (`vscode.lm.registerMcpServerDefinitionProvider`), so any agent in the editor finds it without setup; a command copies its URL for agents that are configured by hand. Tool calls are relayed to the bridge as bridge commands, the way the Panel's are (ADR-0017).

**Four tools, all about looking:**

- `evaluate(expression)` — evaluates an expression against the open Joint Module and its Fixture, with `self` the joint after `process_joinery()`. Returns the value's `repr`, and when it is a Drawable also draws it, labelled with the expression.
- `show(geometry, label, color)` — draws COMPAS geometry, given as its JSON data, in the viewport.
- `snapshot()` — the viewport as an image, so an agent can check its drawing shows what it means before pointing at it.
- `clear()` — removes everything the agent drew.

**What an agent draws is its own layer.** Its marks are kept apart from the Run's `debug.show()` marks and Probes, drawn in their own colour, survive Runs, and go only on `clear()` — or when the developer clears them from the Panel.

**`evaluate` uses a joint of its own.** ADR-0014 refused to evaluate the expression under the caret because a property can change the joint (`self.setback += 5`), and a Probe must show what the Run used. An agent's question is not a Probe: each `evaluate` builds a fresh model from the Fixture, runs the joint once, and evaluates against that copy, which is thrown away. Whatever the expression does to it never reaches the Run, the viewport's beams, or the file.

**No tool writes.** None edits the buffer, the Fixture, or the module on disk. Changing the joint stays the developer's — or the agent's ordinary file editing, which the developer sees and can undo.

## Why

- **Explaining, not fixing.** In a workshop, an agent that fixes a joint replaces the understanding the joint was for. Tools that can only evaluate and draw push agents toward showing why, and leave the fix to whoever is learning.
- **The same environment as the Run.** `evaluate` runs in the Managed Environment (ADR-0016), with the same `compas_timber` and `extraPaths`, so an agent never answers from a different version than the one the developer's code runs on — which a throwaway script in some other interpreter does.
- **MCP rather than an agent of our own.** Developers bring their own agent (Copilot, Claude Code, others); MCP is what they all speak. The extension stays a tool, not a chat.

## Consequences

- A third client of the bridge besides the Run loop and the Panel. Tool calls queue behind a Run in progress, as Panel events do.
- `evaluate` executes code, but only code the developer's environment would already run, in the bridge that already runs their module. The server listens on loopback only, like the viewport socket.
- `snapshot()` needs the webview to render to an image on request — new code in the viewer page.
- `joint-editor run` (no VS Code, ADR-0005) gets no MCP server in this version.
- Open: whether `evaluate` should also accept a line, meaning "with the module's locals at the end of this line" — the question agents most often want answered, and the one ADR-0014's Probe machinery could answer without re-evaluation.
