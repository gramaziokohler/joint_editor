# Runs execute in an Environment the extension owns; the developer's own is opt-in

ADR-0005 has the Worker inherit the interpreter selected in VS Code, so that a joint runs against the developer's working copy of `compas_timber`. That serves one kind of developer - a `compas_timber` contributor co-developing the `fabrication` layer - and fails the other: someone writing a joint in their own package against released `compas_timber`, whose selected interpreter may have no `compas_timber` at all, or the wrong one.

It failed the first kind too, in practice. Running in an interpreter the extension does not own means installing `joint_editor` into it, and on 2026-10-07 doing so replaced an editable `compas_timber` with a pinned git checkout - the wheel's `compas_timber @ git+...` requirement is a direct URL no editable install satisfies - while `--upgrade` moved some twenty unrelated packages, OCCT among them. And at no point did anything say which `compas_timber` was running.

## Decision

There are two **Environments** a Worker can run in, and the developer always sees which one it is.

1. **Managed** (the default). An environment the extension creates, in its own global storage, with uv, from a lockfile the `.vsix` ships. The lockfile pins `compas_timber` (a release, or a `main` commit while ADR-0009 says so) alongside `joint_editor` itself, so the version a Run uses is the extension's version. uv supplies the Python too, so nothing is assumed about the machine beyond uv. Built on first need, behind a progress notification, and rebuilt when the shipped lockfile changes.
2. **Custom** (opt-in, by setting). The Worker runs in an interpreter the developer names - typically one with an editable `compas_timber`. The bridge and the viewer server stay in the Managed Environment; only the Worker crosses over, started with that interpreter as its executable and with the shipped, pure-Python `joint_editor` and `debug` put on its path. Its only requirement is that `compas_timber` imports.

**The extension never installs into an environment it does not own.** The offer to install the vendored wheels into the selected interpreter goes away.

**Which `compas_timber` the Worker imports is always shown** - version, where it imports from, whether that is an editable install, a git checkout or a release - in a status bar item and in the Panel. Reported by the Python side, which is the only side that can know.

**In the Managed mode, the extension selects the Managed Environment as the workspace interpreter** where the selected one has no `compas_timber`. Completion, go-to-definition and the `debug` import are Pylance's, and Pylance reads the selected interpreter; if that has no `compas_timber`, the module the developer is editing is covered in unresolved imports while it runs fine. The two have to agree. This was an offer at first, and a notification that is gone after ten seconds left most workspaces without it; now it is done, with an Undo that is remembered. Only with no folder open, where the selection is all of VS Code's, is it still asked.

### Considered and rejected

- **Python on WebAssembly.** `compas_brep[occ]` is a native OCCT build, the viewer is a uvicorn server, and the Worker leans on `multiprocessing` to kill a hung Run. None of it runs under Pyodide.
- **A prebuilt venv inside the `.vsix`.** A venv is not relocatable - its scripts and `pyvenv.cfg` carry absolute paths - and OCCT alone is some 60 MB per platform. Shipping a lockfile and building on the machine is what uv is for.

## Consequences

- Supersedes ADR-0005's "inherit the interpreter selected in VS Code". The three-part seam itself stands.
- A first activation needs the network and a few minutes. Offline first use is not supported, unless **Joint Editor: Install Its Python Environment** was run beforehand.
- The extension needs uv, and fetches it on first run rather than shipping it, so one `.vsix` serves every platform: a pinned release, checked against checksums recorded in the extension rather than ones downloaded beside it. Never the uv on PATH, which would make the environment depend on what else is installed.
- A new `compas_timber` release reaches Managed users through an extension release.
- In the Custom mode the bridge and the Worker can hold different versions of `compas`. Whatever crosses between them has to be data rather than pickled objects of a version the other side may not have.
- The status bar item is the one new VS Code-shaped piece; what it says is decided in Python.
