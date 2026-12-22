# Joint Editor

[![Marketplace](https://vsmarketplacebadges.dev/version/gramaziokohler.joint-editor.svg)](https://marketplace.visualstudio.com/items?itemName=gramaziokohler.joint-editor)
[![Installs](https://vsmarketplacebadges.dev/installs/gramaziokohler.joint-editor.svg)](https://marketplace.visualstudio.com/items?itemName=gramaziokohler.joint-editor)
[![Publish](https://github.com/gramaziokohler/joint_editor/actions/workflows/publish.yml/badge.svg)](https://github.com/gramaziokohler/joint_editor/actions/workflows/publish.yml)
[![Docs](https://img.shields.io/badge/docs-latest-blue)](https://gramaziokohler.github.io/joint_editor/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A VS Code extension for writing new `compas_timber` joints, with a live loop:
edit the joint, in steps or in Python, and the beam geometry it produces
redraws beside the code as you type. What comes out is an ordinary Python
module you can drop into an installable package.

**Docs:** <https://gramaziokohler.github.io/joint_editor/>

## Install

Install **Joint Editor** from the VS Code Marketplace, then run
**Joint Editor: Install Python Environment** once. It fetches
[uv](https://docs.astral.sh/uv/), Python and a pinned `compas_timber` into the
extension's own storage.

## Develop

You need [uv](https://docs.astral.sh/uv/), Node.js 22+ and VS Code.

```bash
uv sync
cd extension && npm install
```

Open this folder in VS Code and press F5: a second window opens on
[examples/](examples/) with the extension loaded and running against this
repo's `.venv`. Its log is `.joint-editor/extension.log`.

```bash
uv run pytest
uv run mypy src
cd extension && npm run typecheck
```

`cd extension && npm run package` builds a `.vsix`, with the Python wheels it
installs from. The vocabulary is in [CONTEXT.md](CONTEXT.md), the decisions
behind the design in [docs/adr/](docs/adr/).

## Release

Every merge to `main` is a GitHub pre-release with its `.vsix`, for testing.
To publish to the Marketplace, bump `version` in
[extension/package.json](extension/package.json), merge, and push the tag:

```bash
git tag v0.2.0 && git push origin v0.2.0
```

## License

MIT, see [LICENSE](LICENSE).
