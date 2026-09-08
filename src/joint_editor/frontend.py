"""Tier 2 of what the viewer allows: serving our own copy of its frontend.

`compas_threejs` offers three seams for this, all of them documented as
extension points rather than discovered by prodding:

- `App(frontend_dir=...)` - serve a different built frontend than the one
  bundled in the installed package.
- `AppServer.add_static_mount(path, directory)` - serve our own assets on the
  same port, registered *before* the frontend's catch-all mount at "/" so it
  takes priority (that ordering is deliberate upstream, see its docstring).
- `AppServer.add_route(path, endpoint)` - our own HTTP endpoints, same port,
  same timing rule.

What that buys is the thing the Python UI API cannot do at all: the served
page is ours, so a `<style>` and a `<script>` of our own load *same-origin*
with the viewer app and can restyle it, hide parts of it, and draw on top of
it. Nothing reaching into the Simple Browser tab from the extension side
could do that.

This module is only the hosting. What the injected script actually draws is
`joint_editor.panel`'s business, and what this project puts in front of a
developer is `joint_editor.ui`'s - so the page served here does not change
when the UI does.

The copy is **derived at startup, never vendored**. `build_frontend` reads
whatever `compas_threejs` is currently installed, copies it aside, and
injects two lines into its `index.html`. Upgrading the dependency therefore
changes what we serve, with no vendored bundle silently pinning an old
viewer - which is the failure mode ADR-0009 is most concerned about.

What this does *not* buy, and what ADR-0009 says to do about it: the CSS in
`overlay/overlay.css` hides stock UI by selecting class names out of a
minified bundle, because upstream exposes no way to say "this consumer does
not want the view-saving control". That is a workaround, marked as one
there, and the upstream ask is recorded in ADR-0009's open items.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import compas_threejs.viewer as _viewer

# Where our own assets live, from the browser's point of view - and the one
# URL that has to agree with what `_HEAD_INJECTION` writes into the page.
#
# `joint_editor.panel`'s endpoints sit on *sibling* paths rather than nesting
# under this mount: a `StaticFiles` mount matches everything beneath its own
# path, so `/joint-editor/ui/panel` would be answered by the mount with a 404
# instead of reaching the route, and which of the two won would depend on
# registration order. Siblings make that irrelevant.
OVERLAY_URL = "/joint-editor/ui"

# The marker doubles as the idempotency check: an `index.html` already
# carrying it is one we wrote.
_MARKER = "<!-- joint-editor overlay -->"

_HEAD_INJECTION = f"""    {_MARKER}
    <link rel="stylesheet" href="{OVERLAY_URL}/overlay.css" />
    <script type="module" src="{OVERLAY_URL}/overlay.js"></script>
  </head>"""


def stock_frontend_dir() -> Path:
    """The frontend bundled in the installed `compas_threejs`."""
    return Path(_viewer.__file__).parent / "frontend"


def overlay_dir() -> Path:
    """Our own assets - the ones `OVERLAY_URL` serves."""
    return Path(__file__).parent / "overlay"


def inject_overlay(html: str) -> str:
    """Adds our stylesheet and script to `html`'s `<head>`.

    Kept separate from any file handling so the one part with a rule in it is
    testable without a filesystem. Idempotent, and deliberately loud if the
    document it is handed has no `</head>`: silently serving an un-injected
    page would look exactly like an overlay bug.
    """
    if _MARKER in html:
        return html
    if "</head>" not in html:
        message = "compas_threejs index.html has no </head> to inject into"
        raise ValueError(message)
    return html.replace("</head>", _HEAD_INJECTION, 1)


def build_frontend(target: Path) -> Path:
    """Build our served frontend at `target`, and return it.

    Rebuilt from scratch each call rather than patched in place: the source is
    an installed package that can change under us at any time, and a stale
    `assets/index.js` next to a fresh `index.html` is a debugging problem
    nobody should have to have.
    """
    stock = stock_frontend_dir()
    index = stock / "index.html"
    if not index.is_file():
        message = f"no frontend bundled in the installed compas_threejs at {stock}"
        raise FileNotFoundError(message)

    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(stock, target)

    built_index = target / "index.html"
    built_index.write_text(inject_overlay(built_index.read_text()))
    return target
