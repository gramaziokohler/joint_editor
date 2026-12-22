/**
 * The thin host (ADR-0005, issue 07): spawns the Python bridge and the
 * Worker behind it, watches the dirty buffer of any Joint Module and the
 * saved state of its Fixture, applies the idle debounce, and republishes
 * whatever the bridge reports as VS Code diagnostics. No Run outcome is
 * decided here - see `joint_editor.loop` for the ghosting fuse and
 * `joint_editor.server` for the process this extension talks to. The whole
 * Run path stays driveable with no VS Code present via `joint-editor run`
 * from a terminal.
 */
import * as cp from "child_process";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { fixturePathForModule, moduleUriForFixture } from "./fixtures";
import { expandWorkspaceFolder, runEnvironment, selectInterpreter, selectedInterpreter } from "./interpreter";
import { JointModules } from "./jointModules";
import { Logger, installConsoleCapture, resolveLogFilePath, shouldCaptureConsole } from "./log";
import { ManagedEnvironment } from "./managedEnvironment";
import { McpServer } from "./mcp";
import { findsCompasTimber, interpreterState } from "./pythonPackage";
import { BufferEdit, CompasTimberOrigin, PythonBridge, RunDiagnostic } from "./pythonBridge";
import { VIEWER_HOST, ViewerPanel, ViewerServer } from "./viewer";

let log: Logger;
let diagnostics: vscode.DiagnosticCollection;
let bridge: PythonBridge | undefined;
let bridgeStarting: Promise<PythonBridge> | undefined;
let viewportOpened = false;
/** The Joint Module the last Run was of: what the viewport shows, focused or not. */
let lastRunUri: vscode.Uri | undefined;
let viewerServer: ViewerServer;
let viewer: ViewerPanel;
let mcp: McpServer;
let originStatus: vscode.StatusBarItem;
/** The commit and day this extension was built from, set by esbuild.mjs. */
declare const __JOINT_EDITOR_BUILD__: string;
const BUILD = __JOINT_EDITOR_BUILD__;
let jointModules: JointModules;
let managed: ManagedEnvironment;
let workspaceState: vscode.Memento;
// Whether to select the Managed Environment as the workspace interpreter is
// settled once a session, and never again once undone or declined for good.
let interpreterChecked = false;
const INTERPRETER_OFFER_KEY = "jointEditor.interpreterOffer";
let managedFailureShown = false;
let extensionUri: vscode.Uri;
const debounceTimers = new Map<string, ReturnType<typeof setTimeout>>();

// Custom interpreters already reported, so a debounce that fires every
// 300 ms does not stack up a notification per keystroke about the same
// missing package. Per session.
const askedAbout = new Set<string>();

// How long the cursor has to sit still before the bridge is told where it
// is. Shorter than the Run debounce because a control that takes a third of
// a second to appear reads as one that appeared by accident. Landing on a
// variable whose value only a Run can say does cost a Run at the other end
// (ADR-0014), but a warm one is single-digit milliseconds and the bridge
// coalesces them, so this stays sized for how it feels rather than for what
// it costs.
const CURSOR_DEBOUNCE_MS = 150;

let cursorTimer: ReturnType<typeof setTimeout> | undefined;

/** The lines of the step selected on the timeline. */
const stepLines = vscode.window.createTextEditorDecorationType({
  isWholeLine: true,
  backgroundColor: new vscode.ThemeColor("editor.rangeHighlightBackground"),
  overviewRulerColor: new vscode.ThemeColor("editorOverviewRuler.rangeHighlightForeground"),
});

// Edits arriving from a Knob drag, applied strictly in order and counted
// while in flight. Both matter: each edit's range was computed against the
// buffer the one before it produced, so applying them out of order writes
// the wrong characters, and a cursor report sent while any are outstanding
// would hand the bridge a buffer older than the source it is editing.
let editQueue: Promise<void> = Promise.resolve();
let editsInFlight = 0;

// One drag is one undo step: ticks this close together extend the step the
// first one opened, and the step closes once they stop. The slider sends no
// "drag ended", and arrow keys on it tick the same way, so time is the signal.
const DRAG_UNDO_GAP_MS = 500;

interface DragStep {
  editor: vscode.TextEditor;
  version: number;
  // Where the last tick's text is, to close the step on (`closeDragStep`).
  range: vscode.Range;
  text: string;
  timer: ReturnType<typeof setTimeout>;
}

let dragStep: DragStep | undefined;

function config(resource: vscode.Uri): vscode.WorkspaceConfiguration {
  return vscode.workspace.getConfiguration("jointEditor", resource);
}

function fixtureSuffix(resource: vscode.Uri): string {
  return config(resource).get<string>("fixtureSuffix", ".fixture.json");
}

async function ensureBridge(resource: vscode.Uri): Promise<PythonBridge> {
  if (bridge) {
    return bridge;
  }
  if (!bridgeStarting) {
    bridgeStarting = startBridge(resource).finally(() => {
      bridgeStarting = undefined;
    });
  }
  return bridgeStarting;
}

/**
 * The interpreter a Run uses for `resource` (ADR-0016), ready to use: the
 * Managed Environment, built on first need, or a Custom one checked for
 * `joint_editor`. Throws when there is none - having already told the
 * developer why, since a Run that never starts is otherwise silent.
 */
async function pythonForRuns(resource: vscode.Uri): Promise<{ pythonPath: string; isManaged: boolean }> {
  const environment = await runEnvironment(resource);
  if (environment.kind === "managed") {
    let pythonPath: string;
    try {
      pythonPath = await managed.ensure();
    } catch (error) {
      void reportManagedFailure(error as Error);
      throw error;
    }
    return { pythonPath, isManaged: true };
  }

  const { pythonPath } = environment;
  // Ask before spawning, because the failure otherwise arrives as a bridge
  // that exits with a ModuleNotFoundError on stderr - which reaches the
  // output channel and nowhere the developer is looking. The viewport
  // simply never opens.
  const state = await interpreterState(pythonPath, log);
  if (state !== "ready") {
    void reportCustomInterpreter(state, pythonPath);
    throw new Error(
      state === "missing-package"
        ? `${pythonPath} has no joint_editor installed`
        : `${pythonPath} is not a working interpreter`,
    );
  }
  return { pythonPath, isManaged: false };
}

async function startBridge(resource: vscode.Uri): Promise<PythonBridge> {
  const { pythonPath, isManaged } = await pythonForRuns(resource);

  const workspaceFolder = vscode.workspace.getWorkspaceFolder(resource);
  const cwd = workspaceFolder ? workspaceFolder.uri.fsPath : path.dirname(resource.fsPath);
  // The bridge attaches to this extension's viewer server rather than
  // starting one of its own (ADR-0017), so the scene it pushes from scratch
  // replaces whatever the last bridge left in the viewport.
  const port = await viewerServer.start();
  viewer.reset();
  // `--no-browser` for good measure: with a server already listening the
  // bridge attaches and has nothing to open, but a bridge that somehow
  // found none must not launch a browser of its own.
  const args = ["--host", VIEWER_HOST, "--port", String(port), "--no-browser"];
  const extraPaths = vscode.workspace
    .getConfiguration("jointEditor", resource)
    .get<string[]>("extraPaths", [])
    .map((entry) => expandWorkspaceFolder(entry, resource));
  const env = { ...process.env };
  if (extraPaths.length > 0) {
    env.PYTHONPATH = [...extraPaths, env.PYTHONPATH].filter(Boolean).join(path.delimiter);
  }
  log.info(`starting bridge: ${pythonPath} -m joint_editor.server ${args.join(" ")} (cwd ${cwd}, PYTHONPATH ${env.PYTHONPATH ?? ""})`);
  const started = new PythonBridge(pythonPath, args, cwd, log, {
    onEdit: applyBufferEdit,
    onRewrite: rewriteModule,
    onHighlight: highlightLines,
    onShowCode: (path) => void showCode(path),
    onTimeline: (state) => viewer.showTimeline(state),
    onDiagnostics: (path, reported) => publishDiagnostics(vscode.Uri.file(path), reported),
    onExit: () => {
      // Only if it is still *the* bridge: a slow death arriving after a
      // replacement is already up must not throw the replacement away.
      if (bridge === started) {
        bridge = undefined;
        originStatus.hide();
      }
    },
  }, env);
  await started.waitUntilReady();
  log.info("bridge ready");
  showOrigin(started.origin, isManaged ? undefined : pythonPath);
  bridge = started;
  if (isManaged) {
    // Once a module is open, not when its interpreter is first asked for: a new joint's
    // dialogs would cover what this says.
    void selectManaged(resource, pythonPath);
  }
  return started;
}

/**
 * Puts which `compas_timber` the Runs import in the status bar, for as long
 * as the bridge that said so is alive (ADR-0016). The same thing the Panel
 * says in the viewport, here because the viewport is not always open - and
 * this is the question to have answered before trusting anything it shows.
 * `customPython` is the interpreter of a Custom Environment; without one,
 * the Runs are in the Managed Environment.
 */
function showOrigin(origin: CompasTimberOrigin | undefined, customPython: string | undefined): void {
  if (!origin) {
    originStatus.hide();
    return;
  }
  originStatus.text = `$(package) compas_timber ${origin.summary} · editor ${BUILD.split(" ")[0]}`;
  originStatus.tooltip = [
    `Joint Editor build ${BUILD}`,
    `Joint Editor Runs import compas_timber ${origin.summary}`,
    `from ${origin.location ?? "nowhere - it is not installed"}`,
    origin.source ? `(${origin.source})` : "",
    customPython ? `in ${customPython}, the Custom Environment` : "in Joint Editor's Managed Environment",
  ]
    .filter(Boolean)
    .join("\n");
  originStatus.show();
}

/** Runs the Joint Module in the active editor; or, with the viewport or a settings file in front, the one it shows. */
function rerunActive(): void {
  const active = vscode.window.activeTextEditor?.document;
  const shown = lastRunUri && vscode.workspace.textDocuments.find((doc) => doc.uri.toString() === lastRunUri?.toString());
  const document = active && jointModules.known(active) ? active : shown;
  if (document) {
    scheduleModuleRun(document);
  }
}

/** Once: what went wrong building the Managed Environment, and a way to try again. */
async function reportManagedFailure(error: Error, askedFor = false): Promise<void> {
  if (managedFailureShown && !askedFor) {
    return;
  }
  managedFailureShown = true;
  const picked = await vscode.window.showErrorMessage(
    `Joint Editor could not set up its Python environment: ${error.message}`,
    "Retry",
    "Show Log",
  );
  if (picked === "Retry") {
    managedFailureShown = false;
    managed.forgetFailure();
    // A Run retries the build only if a Joint Module is open, which a command does not need.
    if (askedFor) {
      await installEnvironment();
    } else {
      rerunActive();
    }
  } else if (picked === "Show Log") {
    log.show();
  }
}

/** Builds the Managed Environment now, rather than when the first Joint Module needs it. */
async function installEnvironment(): Promise<void> {
  const already = managed.pythonIfReady() !== undefined;
  managed.forgetFailure();
  let pythonPath: string;
  try {
    pythonPath = await managed.ensure();
  } catch (error) {
    void reportManagedFailure(error as Error, true);
    return;
  }
  const resource = vscode.workspace.workspaceFolders?.[0]?.uri;
  const isCustom = vscode.workspace.getConfiguration("jointEditor", resource).get<string>("environment") === "custom";
  void vscode.window.showInformationMessage(
    (already
      ? 'Joint Editor\'s Python environment is already installed. "Rebuild Python Environment" starts it over.'
      : "Joint Editor's Python environment is installed.") +
      (isCustom ? ' Joint Modules here do not use it: jointEditor.environment is set to "custom".' : ""),
  );
  if (resource && !isCustom) {
    void selectManaged(resource, pythonPath);
  }
  if (!already) {
    rerunActive();
  }
}

/**
 * Says that a Custom Environment cannot run a Joint Module, and offers the
 * Managed one. What it never offers is to install into it: an interpreter
 * the developer chose is theirs to change (ADR-0016).
 */
async function reportCustomInterpreter(state: "missing-package" | "unusable", pythonPath: string): Promise<void> {
  if (askedAbout.has(pythonPath)) {
    return;
  }
  askedAbout.add(pythonPath);

  const message =
    state === "unusable"
      ? `Joint Editor: ${pythonPath} did not run, so no Joint Module can run in it.`
      : `Joint Editor: ${pythonPath} has no joint_editor, so no Joint Module can run in it. ` +
        "Install it there yourself, or let Joint Editor use its own environment.";
  const picked = await vscode.window.showErrorMessage(
    message,
    "Use Joint Editor's Environment",
    "Select Interpreter",
    "Show Log",
  );
  if (picked === "Use Joint Editor's Environment") {
    askedAbout.delete(pythonPath);
    // `onDidChangeConfiguration` restarts the bridge and Runs again.
    await vscode.workspace
      .getConfiguration("jointEditor")
      .update("environment", "managed", vscode.ConfigurationTarget.Workspace);
  } else if (picked === "Select Interpreter") {
    askedAbout.delete(pythonPath);
    await vscode.commands.executeCommand("python.setInterpreter");
  } else if (picked === "Show Log") {
    log.show();
  }
}

/**
 * Makes the Managed Environment the workspace's selected interpreter - but
 * only where the selected one cannot find `compas_timber`, which is when
 * Pylance leaves the developer's joint covered in unresolved imports while it
 * runs fine. A `compas_timber` developer whose interpreter has their own
 * checkout keeps it, and Undo is remembered for the workspace.
 */
async function selectManaged(resource: vscode.Uri, managedPython: string): Promise<void> {
  if (interpreterChecked || workspaceState.get(INTERPRETER_OFFER_KEY) === "never") {
    return;
  }
  interpreterChecked = true;
  const before = await selectedInterpreter(resource);
  if (before === managedPython || (await findsCompasTimber(before, log))) {
    return;
  }
  // With no folder open the selection is not the workspace's but VS Code's own, so that is asked.
  if (!vscode.workspace.getWorkspaceFolder(resource)) {
    const picked = await vscode.window.showInformationMessage(
      "The interpreter VS Code has selected has no compas_timber, so the imports in a Joint Module will not " +
        "resolve in the editor. Select Joint Editor's Python environment instead?",
      "Select It",
      "Not Now",
      "Don't Ask Again",
    );
    if (picked === "Don't Ask Again") {
      await workspaceState.update(INTERPRETER_OFFER_KEY, "never");
    }
    if (picked !== "Select It") {
      return;
    }
  }
  try {
    await selectInterpreter(managedPython, resource);
  } catch (error) {
    log.warn(`selecting ${managedPython} failed: ${(error as Error).message}`);
  }
  const now = await selectedInterpreter(resource);
  if (now !== managedPython && !(await findsCompasTimber(now, log))) {
    log.warn(`selecting ${managedPython} did not take; the selected interpreter is still ${now}`);
    void vscode.window.showWarningMessage(
      `Joint Editor could not select its environment. Run "Python: Select Interpreter", choose ` +
        `"Enter interpreter path…" and paste ${managedPython}`,
    );
    return;
  }
  log.info(`selected the managed environment's interpreter, ${managedPython}, in place of ${before}`);
  const picked = await vscode.window.showInformationMessage(
    "Joint Editor selected its Python environment, so that the imports in your joints resolve in the editor.",
    "Undo",
  );
  if (picked === "Undo") {
    await workspaceState.update(INTERPRETER_OFFER_KEY, "never");
    try {
      await selectInterpreter(before, resource);
    } catch (error) {
      log.warn(`going back to ${before} failed: ${(error as Error).message}`);
      void vscode.window.showWarningMessage(`Joint Editor could not go back to ${before}: ${(error as Error).message}`);
    }
  }
}

/**
 * The interpreter that asks `joint_editor.outline` whether a file is a Joint
 * Module. Any will do - it is stdlib-only and read from the bundled wheel -
 * so this never builds the Managed Environment just to find out whether one
 * is needed.
 */
async function interpreterForOutline(resource: vscode.Uri): Promise<string> {
  const environment = await runEnvironment(resource);
  if (environment.kind === "custom") {
    return environment.pythonPath;
  }
  return managed.pythonIfReady() ?? (await selectedInterpreter(resource));
}

/** Drops the bridge, so the next Run starts one in whatever Environment is current. */
function restartBridge(): void {
  bridge?.dispose();
  bridge = undefined;
  originStatus.hide();
}

/** `joint-editor` with these arguments, to its end. */
function runCli(
  pythonPath: string,
  args: string[],
  cwd: string | undefined,
): Promise<{ code: number | null; stdout: string; stderr: string }> {
  log.info(`${pythonPath} -m joint_editor.cli ${args.join(" ")}`);
  return new Promise((resolve) => {
    cp.execFile(pythonPath, ["-m", "joint_editor.cli", ...args], { cwd }, (error, stdout, stderr) => {
      resolve({ code: error ? (typeof error.code === "number" ? error.code : null) : 0, stdout, stderr });
    });
  });
}

/** Whether a new joint at `target` would land on a module or a Fixture already there - which `joint-editor new` refuses. */
function jointExists(target: vscode.Uri): boolean {
  return fs.existsSync(target.fsPath) || fs.existsSync(fixturePathForModule(target, fixtureSuffix(target)));
}

/** `my_joint.py` in `dir`, or `my_joint_2.py`, `my_joint_3.py`... - the first that is free. */
function freeJointName(dir: vscode.Uri): vscode.Uri {
  for (let n = 1; ; n++) {
    const candidate = vscode.Uri.joinPath(dir, n === 1 ? "my_joint.py" : `my_joint_${n}.py`);
    if (!jointExists(candidate)) {
      return candidate;
    }
  }
}

/**
 * Where a new joint goes: beside whatever is open, so a second one lands next to the first, or the workspace root.
 * The name offered is a free one, and a place already taken is asked again: the save dialog's "replace?" would
 * otherwise be answered yes, `joint-editor new` would refuse, and the old joint would stay on screen as if it were
 * the new one.
 */
async function askWhere(title: string): Promise<vscode.Uri | undefined> {
  const editor = vscode.window.activeTextEditor;
  const near =
    editor && editor.document.uri.scheme === "file"
      ? vscode.Uri.file(path.dirname(editor.document.uri.fsPath))
      : vscode.workspace.workspaceFolders?.[0]?.uri;
  let suggested = near ? freeJointName(near) : undefined;
  for (;;) {
    const target = await vscode.window.showSaveDialog({
      title,
      defaultUri: suggested,
      filters: { "Joint Module": ["py"] },
      saveLabel: "Create Joint",
    });
    if (!target || !jointExists(target)) {
      return target;
    }
    const again = await vscode.window.showWarningMessage(
      `${path.basename(target.fsPath)} is already a joint, and a new one never replaces it. Pick another name.`,
      { modal: true },
      "Pick Another Name",
    );
    if (!again) {
      return undefined;
    }
    suggested = freeJointName(vscode.Uri.file(path.dirname(target.fsPath)));
  }
}

/** Asks which of the timeline's templates to start from; the list is the Python side's. */
async function pickTemplate(): Promise<string | undefined> {
  const resource = vscode.window.activeTextEditor?.document.uri ?? vscode.workspace.workspaceFolders?.[0]?.uri;
  let pythonPath: string;
  try {
    // Before the picker, not in it: it closes when anything else takes the focus, and a first build takes minutes.
    ({ pythonPath } = await pythonForRuns(resource ?? extensionUri));
  } catch {
    return undefined; // already reported
  }
  const items = runCli(pythonPath, ["templates"], undefined).then(({ code, stdout, stderr }) => {
    if (code !== 0) {
      throw new Error(stderr.trim() || `exited with code ${code}`);
    }
    return JSON.parse(stdout) as { key: string; label: string; detail: string }[];
  });
  try {
    const picked = await vscode.window.showQuickPick(items, {
      title: "Joint Editor: New Joint from Catalogue",
      placeHolder: "What to start from; every step of it can be changed",
      matchOnDetail: true,
    });
    return picked?.key;
  } catch (error) {
    log.warn(`no templates: ${(error as Error).message}`);
    return undefined;
  }
}

/**
 * Scaffolds the Starter, or one of the timeline's templates, at `target` and opens it - which is all it takes for
 * the first Run, since opening a Joint Module Runs it.
 *
 * Which files, what the class is called and whether it is safe to write are
 * all `joint-editor new`'s call (ADR-0005); this only picks the place and
 * opens what comes back. In particular, a save dialog's "replace?" is not a
 * licence to overwrite: the Python side refuses an existing module or
 * Fixture regardless, and that refusal is what reaches the developer.
 */
async function newJointAt(target: vscode.Uri, template?: string): Promise<void> {
  let pythonPath: string;
  try {
    ({ pythonPath } = await pythonForRuns(target));
  } catch {
    return; // already reported
  }

  const args = ["new", target.fsPath, "--fixture-suffix", fixtureSuffix(target), ...(template ? ["--timeline", template] : [])];
  const outcome = await runCli(pythonPath, args, path.dirname(target.fsPath));

  if (outcome.code !== 0) {
    const reason = outcome.stderr.trim().replace(/^error: /, "") || `exited with code ${outcome.code}`;
    log.warn(`scaffolding failed: ${reason}`);
    void vscode.window.showErrorMessage(`Joint Editor: ${reason}`);
    return;
  }

  const [modulePath] = outcome.stdout.trim().split(/\r?\n/);
  const document = await vscode.workspace.openTextDocument(vscode.Uri.file(modulePath));
  const editor = await vscode.window.showTextDocument(document);
  // Opened over the viewport, it makes way now, not once its first Run is back (`runIfJointModule`).
  if (viewer.coveredIn(editor.viewColumn)) {
    await vscode.commands.executeCommand("workbench.action.moveEditorToLeftGroup");
  }
}

/**
 * Shows the viewport unless `jointEditor.viewportLocation` says not to - a
 * webview of this extension's own, beside the code, that does not take the
 * focus from the developer typing (ADR-0017).
 */
function openViewport(resource: vscode.Uri): void {
  if (config(resource).get<string>("viewportLocation", "editor") !== "none") {
    viewer.open();
  }
}

function severityFor(severity: string): vscode.DiagnosticSeverity {
  return severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning;
}

/**
 * Republishes what the bridge reported, whether it came back from a Run this
 * extension asked for or arrived on its own from a Knob drag. One function
 * for both, so a value reached by dragging is squiggled exactly like one
 * reached by typing.
 */
function publishDiagnostics(uri: vscode.Uri, reported: RunDiagnostic[]): void {
  diagnostics.set(
    uri,
    reported.map((diagnostic) => {
      const zeroBasedLine = diagnostic.line !== null ? Math.max(0, diagnostic.line - 1) : 0;
      const range = new vscode.Range(zeroBasedLine, 0, zeroBasedLine, Number.MAX_SAFE_INTEGER);
      const vsDiagnostic = new vscode.Diagnostic(range, diagnostic.message, severityFor(diagnostic.severity));
      vsDiagnostic.source = "joint-editor";
      return vsDiagnostic;
    }),
  );
}

/**
 * Writes a dragged Knob's new value into the buffer - the one place this
 * extension changes the developer's own file.
 *
 * It is an ordinary edit, deliberately: it lands in the undo stack, it makes
 * the file dirty, and the change event it provokes schedules a Run like any
 * keystroke would. What the developer ends the drag on is what the file
 * says, with nothing left to save or commit. A whole drag is one undo step
 * (`DRAG_UNDO_GAP_MS`), so ⌘Z returns to where it began.
 *
 * The bridge decided the range and the text (ADR-0005); this queues it
 * behind whatever is already going in, because edits are asynchronous
 * and a drag produces one of these every 60 ms.
 */
function applyBufferEdit(edit: BufferEdit): void {
  queueEdit(edit.path, async () => {
    const document = vscode.workspace.textDocuments.find((doc) => doc.uri.fsPath === edit.path);
    if (!document || edit.line - 1 >= document.lineCount) {
      // The module was closed mid-drag, or the buffer has moved on past
      // what the bridge was editing. Dropping it is safe: the bridge holds
      // the value, and the next Run is what reconciles the two. Said, though:
      // a path that never matches looks like a slider that doesn't write.
      log.warn(`knob edit dropped: no open document at ${edit.path} with line ${edit.line}`);
      return;
    }
    const line = edit.line - 1;
    const range = new vscode.Range(line, edit.start, line, edit.end);
    const editor = vscode.window.visibleTextEditors.find((candidate) => candidate.document === document);
    if (!editor) {
      // Undo stops belong to an editor, and this module is not in one on
      // screen: an undo entry per tick, then, rather than no edit at all.
      const workspaceEdit = new vscode.WorkspaceEdit();
      workspaceEdit.replace(document.uri, range, edit.text);
      if (!(await vscode.workspace.applyEdit(workspaceEdit))) {
        log.warn(`VS Code refused a knob edit to ${edit.path}`);
      }
      return;
    }

    // Continuing only if nothing but this drag has touched the buffer since.
    const continuing = dragStep?.editor.document === document && dragStep.version === document.version;
    clearTimeout(dragStep?.timer);
    dragStep = undefined;
    const applied = await editor.edit((builder) => builder.replace(range, edit.text), {
      undoStopBefore: !continuing,
      undoStopAfter: false,
    });
    if (!applied) {
      log.warn(`VS Code refused a knob edit to ${edit.path}`);
      return;
    }
    const step: DragStep = {
      editor,
      version: document.version,
      range: new vscode.Range(line, edit.start, line, edit.start + edit.text.length),
      text: edit.text,
      timer: setTimeout(() => closeDragStep(step), DRAG_UNDO_GAP_MS),
    };
    dragStep = step;
  });
}

/**
 * Ends the undo step a drag has been building, so the next edit - typing,
 * or another drag - is an undo step of its own.
 *
 * The API places an undo stop only alongside an edit, so this rewrites the
 * last tick's text over itself. Not when anything else has edited the buffer
 * since: that range may no longer hold the text.
 */
function closeDragStep(step: DragStep): void {
  queueEdit(step.editor.document.uri.fsPath, async () => {
    if (dragStep !== step) {
      return;
    }
    dragStep = undefined;
    if (step.editor.document.version !== step.version) {
      return;
    }
    await step.editor.edit((builder) => builder.replace(step.range, step.text), {
      undoStopBefore: false,
      undoStopAfter: true,
    });
  });
}

/** Does `work` on the module at `path` once everything queued before it is done. */
function queueEdit(path: string, work: () => Promise<void>): void {
  editsInFlight += 1;
  editQueue = editQueue
    .then(work)
    .catch((error: Error) => {
      log.warn(`could not apply an edit to ${path}: ${error.message}`);
    })
    .finally(() => {
      editsInFlight -= 1;
    });
}

/**
 * Gives a module the text its timeline makes (ADR-0020), as one ordinary edit
 * of the lines that differ - so it can be undone, and the cursor, the folds
 * and the scroll stay where they are.
 *
 * The bridge sends the whole text rather than a range: the lines are worked
 * out here, against the buffer as it is now, so an edit that crossed this one
 * on its way can't put it in the wrong place.
 *
 * The code's tab may be closed - the timeline is a way of working without it.
 * The edit is then saved at once, since there is no tab to leave it unsaved in.
 */
function rewriteModule(path: string, source: string): void {
  queueEdit(path, async () => {
    const uri = vscode.Uri.file(path);
    const open = vscode.workspace.textDocuments.find((doc) => doc.uri.fsPath === path);
    const document = open ?? (await vscode.workspace.openTextDocument(uri));
    const before = document.getText().split(/\r?\n/);
    const after = source.split("\n");
    let start = 0;
    while (start < before.length && start < after.length && before[start] === after[start]) {
      start += 1;
    }
    let kept = 0;
    while (
      kept < before.length - start &&
      kept < after.length - start &&
      before[before.length - 1 - kept] === after[after.length - 1 - kept]
    ) {
      kept += 1;
    }
    if (start === before.length && start === after.length) {
      return;
    }
    // From the end of the last line kept to the start of the next one, so that whole lines go
    // and come, the first and the last of the file included.
    const eol = document.eol === vscode.EndOfLine.CRLF ? "\r\n" : "\n";
    const lines = after.slice(start, after.length - kept);
    const gone = before.length - start - kept;
    const edit = new vscode.WorkspaceEdit();
    if (kept > 0) {
      const text = lines.map((line) => line + eol).join("");
      edit.replace(uri, new vscode.Range(start, 0, start + gone, 0), text);
    } else {
      const from = start > 0 ? document.lineAt(start - 1).range.end : new vscode.Position(0, 0);
      const text = (start > 0 ? lines.map((line) => eol + line) : [lines.join(eol)]).join("");
      edit.replace(uri, new vscode.Range(from, document.lineAt(document.lineCount - 1).range.end), text);
    }
    if (!(await vscode.workspace.applyEdit(edit))) {
      log.warn(`VS Code refused the timeline's edit to ${path}`);
    } else if (!isInATab(uri)) {
      await document.save();
    }
  });
}

function isInATab(uri: vscode.Uri): boolean {
  return vscode.window.tabGroups.all.some((group) => hasTab(group, uri));
}

function hasTab(group: vscode.TabGroup, uri: vscode.Uri): boolean {
  return group.tabs.some((tab) => tab.input instanceof vscode.TabInputText && tab.input.uri.fsPath === uri.fsPath);
}

/** Brings a module's code up next to the viewport: in the tab it has, or a new one that doesn't cover the view. */
async function showCode(path: string): Promise<void> {
  const uri = vscode.Uri.file(path);
  const groups = vscode.window.tabGroups.all;
  const group = groups.find((one) => hasTab(one, uri)) ?? groups.find((one) => one.viewColumn !== viewer.column);
  await vscode.window.showTextDocument(uri, { viewColumn: group?.viewColumn, preview: false });
  if (!group) {
    await vscode.commands.executeCommand("workbench.action.moveEditorToLeftGroup");
  }
}

/** Marks the selected step's lines wherever the module is on screen, and scrolls to them if they are not in sight. */
function highlightLines(path: string, lines: [number, number] | null): void {
  // After the edits before it: the lines are the new text's.
  queueEdit(path, async () => {
    for (const editor of vscode.window.visibleTextEditors) {
      if (editor.document.uri.fsPath !== path) {
        continue;
      }
      const range = lines && new vscode.Range(lines[0] - 1, 0, lines[1] - 1, 0);
      editor.setDecorations(stepLines, range ? [range] : []);
      if (range) {
        editor.revealRange(range, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
      }
    }
  });
}

/**
 * Tells the bridge where the cursor is, so it can offer a Knob for the
 * variable under it - or, where the source cannot say what that variable
 * holds, a Probe that draws it (ADR-0014). Which of the two, or neither, is
 * entirely the bridge's call - this side does not look at the line, only at
 * whether the file is a Joint Module at all.
 *
 * Never starts a bridge: clicking around in a Python file is not a reason to
 * spawn a Worker, and until a Run has happened there is no viewport for a
 * Knob to appear in anyway.
 */
function reportCursor(editor: vscode.TextEditor | undefined): void {
  if (!bridge || !editor || editor.document.languageId !== "python") {
    return;
  }
  const document = editor.document;
  if (!jointModules.known(document)) {
    return;
  }

  if (cursorTimer) {
    clearTimeout(cursorTimer);
  }
  cursorTimer = setTimeout(() => {
    cursorTimer = undefined;
    const active = vscode.window.activeTextEditor;
    if (!bridge || editsInFlight > 0 || !active || active.document !== document) {
      return;
    }
    void bridge
      .cursor({
        modulePath: document.uri.fsPath,
        moduleSource: document.getText(),
        fixturePath: fixturePathForModule(document.uri, fixtureSuffix(document.uri)),
        line: active.selection.active.line + 1,
      })
      .catch((error: Error) => log.debug(`cursor report failed: ${error.message}`));
  }, CURSOR_DEBOUNCE_MS);
}

async function triggerRun(moduleUri: vscode.Uri, moduleSource: string, fixturePath: string): Promise<void> {
  try {
    lastRunUri = moduleUri;
    const activeBridge = await ensureBridge(moduleUri);
    const fuseSeconds = config(moduleUri).get<number>("ghostFuseSeconds", 1);
    const response = await activeBridge.run({
      modulePath: moduleUri.fsPath,
      moduleSource,
      fixturePath,
      fuseSeconds,
    });

    publishDiagnostics(moduleUri, response.diagnostics);

    // Only after a Run has come back, so the viewport opens on a joint rather
    // than on an empty scene while the Managed Environment is still building.
    if (!viewportOpened) {
      viewportOpened = true;
      openViewport(moduleUri);
    }
    // The bridge only learns about the cursor from this side, and the first
    // Run is the first moment there is a bridge to tell - so a module opened
    // with the cursor already sitting on a variable gets its Knob without
    // the developer having to move it.
    reportCursor(vscode.window.activeTextEditor);
  } catch (error) {
    log.error(`Run failed: ${(error as Error).message}`);
  }
}

/**
 * Only for a file already known to be a Joint Module: asking on every
 * keystroke would be a process per keystroke. One that is not yet known is
 * asked again when it is saved (`checkOnSave`).
 */
function scheduleModuleRun(document: vscode.TextDocument): void {
  const suffix = fixtureSuffix(document.uri);
  if (!jointModules.known(document)) {
    return;
  }

  const key = document.uri.toString();
  const existingTimer = debounceTimers.get(key);
  if (existingTimer) {
    clearTimeout(existingTimer);
  }

  const debounceMs = config(document.uri).get<number>("debounceMs", 300);
  const timer = setTimeout(() => {
    debounceTimers.delete(key);
    if (editsInFlight > 0) {
      // What the viewport just changed is not all in the buffer yet, and the bridge has Run it:
      // this text would take it back.
      scheduleModuleRun(document);
      return;
    }
    void triggerRun(document.uri, document.getText(), fixturePathForModule(document.uri, suffix));
  }, debounceMs);
  debounceTimers.set(key, timer);
}

/**
 * A Fixture written to disk - saved here, or exported by Grasshopper - Runs its joint again, if
 * the joint is open: one that is not would take the viewport over from the one being worked on.
 * Debounced like a keystroke, since the bridge writes this file itself while the editor may
 * still be taking an edit it made.
 */
function runForFixtureChange(fixtureUri: vscode.Uri): void {
  const moduleUri = moduleUriForFixture(fixtureUri, fixtureSuffix(fixtureUri));
  const document = moduleUri && vscode.workspace.textDocuments.find((doc) => doc.uri.toString() === moduleUri.toString());
  if (document) {
    scheduleModuleRun(document);
  }
}

/**
 * Opening a Joint Module Runs it once, rather than only starting the bridge:
 * a developer who opens a module and touches nothing should see its beams,
 * not an empty viewport waiting for a keystroke.
 */
async function runIfJointModule(document: vscode.TextDocument): Promise<void> {
  if (document.languageId !== "python" || document.uri.scheme !== "file") {
    return;
  }
  const suffix = fixtureSuffix(document.uri);
  const pythonPath = await interpreterForOutline(document.uri);
  if (!(await jointModules.check(document, pythonPath, suffix))) {
    return;
  }
  await triggerRun(document.uri, document.getText(), fixturePathForModule(document.uri, suffix));
  // With only the viewport open, as someone working on the timeline has it, a file opens on top of it.
  // The file makes way, not the viewport: revealing that elsewhere makes its tab a preview, which
  // the next file opened would replace.
  const editor = vscode.window.activeTextEditor;
  if (editor?.document === document && viewer.coveredIn(editor.viewColumn)) {
    await vscode.commands.executeCommand("workbench.action.moveEditorToLeftGroup");
  }
}

/**
 * A file that was not a Joint Module when it opened may be one now - the
 * developer just wrote the class. Saving is when that is asked again.
 */
function checkOnSave(document: vscode.TextDocument): void {
  if (document.languageId !== "python" || jointModules.known(document)) {
    return;
  }
  jointModules.forget(document);
  void runIfJointModule(document);
}

export function activate(context: vscode.ExtensionContext): void {
  log = new Logger("Joint Editor");
  const resource = vscode.workspace.workspaceFolders?.[0]?.uri;
  const logFilePath = resolveLogFilePath(resource);
  if (logFilePath) {
    log.openFile(logFilePath);
  }
  log.info(`Joint Editor build ${BUILD}`);
  diagnostics = vscode.languages.createDiagnosticCollection("jointEditor");
  extensionUri = context.extensionUri;
  jointModules = new JointModules(log, extensionUri, context.extensionMode === vscode.ExtensionMode.Development);
  managed = new ManagedEnvironment(context.globalStorageUri, extensionUri, log);
  workspaceState = context.workspaceState;
  originStatus = vscode.window.createStatusBarItem("jointEditor.compasTimber", vscode.StatusBarAlignment.Right, 100);
  originStatus.name = "Joint Editor: compas_timber";
  originStatus.command = "jointEditor.showLog";
  viewerServer = new ViewerServer(log);
  viewer = new ViewerPanel(extensionUri, viewerServer, log, async (cmd, body) => {
    if (!bridge) {
      throw new Error("joint-editor bridge is not running");
    }
    return bridge.panel(cmd, body);
  });
  mcp = new McpServer(
    {
      agent: (cmd, body) =>
        bridge ? bridge.agent(cmd, body) : Promise.reject(new Error("Joint Editor is not running: open a Joint Module in the editor")),
      snapshot: () => viewer.snapshot(),
    },
    log,
  );
  context.subscriptions.push(log, diagnostics, originStatus, viewer, viewerServer, mcp);
  // So any agent in the editor finds it without setup. VS Code before 1.101 has no MCP API.
  if (typeof vscode.lm?.registerMcpServerDefinitionProvider === "function") {
    context.subscriptions.push(
      vscode.lm.registerMcpServerDefinitionProvider("jointEditor.mcp", {
        onDidChangeMcpServerDefinitions: mcp.onDidStart,
        provideMcpServerDefinitions: () =>
          mcp.url ? [new vscode.McpHttpServerDefinition("Joint Editor", vscode.Uri.parse(mcp.url))] : [],
      }),
    );
  }
  // Up from activation, not the first Run, so an agent that connects when its session starts
  // (Claude Code reading .mcp.json) finds it; tools say so when there is no bridge yet (ADR-0018).
  mcp
    .start(vscode.workspace.getConfiguration("jointEditor").get<number>("mcpPort", 7457))
    .catch((error: Error) => log.error(`MCP server: ${error.message}`));

  // Before anything else this activation does, so that the console lines it
  // provokes are captured too.
  if (shouldCaptureConsole(resource)) {
    context.subscriptions.push(installConsoleCapture(log));
  }

  log.info(`activated (extension ${context.extension.packageJSON.version})`);

  // A Joint Module already open when the extension activates should get a
  // viewport too, not only ones opened or edited from this point on.
  for (const document of vscode.workspace.textDocuments) {
    void runIfJointModule(document);
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((document) => void runIfJointModule(document)),
    vscode.workspace.onDidCloseTextDocument((document) => jointModules.forget(document)),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.showLog", () => {
      log.show();
      const currentPath = log.logFilePath;
      if (currentPath) {
        void vscode.window.showInformationMessage(`Joint Editor is also logging to ${currentPath}`);
      }
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.installEnvironment", installEnvironment),
    vscode.commands.registerCommand("jointEditor.rebuildEnvironment", async () => {
      // Its interpreter is about to be deleted out from under it.
      restartBridge();
      try {
        await managed.rebuild();
      } catch (error) {
        void reportManagedFailure(error as Error, true);
        return;
      }
      rerunActive();
    }),
  );

  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (["environment", "pythonPath", "extraPaths"].some((key) => event.affectsConfiguration(`jointEditor.${key}`))) {
        log.info("environment settings changed; restarting the bridge");
        restartBridge();
        rerunActive();
      } else if (event.affectsConfiguration("jointEditor.expertMode")) {
        rerunActive(); // the Run sends the panels a state, and the setting with it
      }
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.newJoint", async () => {
      const target = await askWhere("Joint Editor: New Joint from Starter");
      if (target) {
        await newJointAt(target);
      }
    }),
    vscode.commands.registerCommand("jointEditor.newTimelineJoint", async () => {
      const template = await pickTemplate();
      const target = template && (await askWhere("Joint Editor: New Joint from Catalogue"));
      if (target) {
        await newJointAt(target, template);
      }
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.copyMcpUrl", async () => {
      const url = await mcp.start();
      await vscode.env.clipboard.writeText(url);
      void vscode.window.showInformationMessage(`Copied ${url} - give it to your agent as an MCP server (HTTP).`);
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.openViewport", () => {
      viewportOpened = true;
      viewer.open();
    }),
  );

  context.subscriptions.push(
    vscode.workspace.onDidChangeTextDocument((event) => {
      if (event.document.languageId !== "python" || event.contentChanges.length === 0) {
        return;
      }
      scheduleModuleRun(event.document);
    }),
  );

  context.subscriptions.push(
    vscode.window.onDidChangeTextEditorSelection((event) => reportCursor(event.textEditor)),
  );

  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor((editor) => reportCursor(editor)),
  );

  const fixtureWatcher = vscode.workspace.createFileSystemWatcher("**/*.json");
  context.subscriptions.push(
    fixtureWatcher,
    fixtureWatcher.onDidCreate(runForFixtureChange),
    fixtureWatcher.onDidChange(runForFixtureChange),
    vscode.workspace.onDidSaveTextDocument(checkOnSave),
  );
}

export function deactivate(): void {
  log?.info("deactivating");
  for (const timer of debounceTimers.values()) {
    clearTimeout(timer);
  }
  debounceTimers.clear();
  if (cursorTimer) {
    clearTimeout(cursorTimer);
    cursorTimer = undefined;
  }
  bridge?.dispose();
  bridge = undefined;
}
