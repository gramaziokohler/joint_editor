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
import { runEnvironment, selectInterpreter, selectedInterpreter } from "./interpreter";
import { JointModules } from "./jointModules";
import { Logger, installConsoleCapture, resolveLogFilePath, shouldCaptureConsole } from "./log";
import { ManagedEnvironment } from "./managedEnvironment";
import { findsCompasTimber, interpreterState } from "./pythonPackage";
import { BufferEdit, CompasTimberOrigin, PythonBridge, RunDiagnostic } from "./pythonBridge";

let log: Logger;
let diagnostics: vscode.DiagnosticCollection;
let bridge: PythonBridge | undefined;
let bridgeStarting: Promise<PythonBridge> | undefined;
let viewportOpened = false;
let originStatus: vscode.StatusBarItem;
let jointModules: JointModules;
let managed: ManagedEnvironment;
let workspaceState: vscode.Memento;
// Asked at most once a session whether to select the Managed Environment as
// the workspace interpreter, and never again once declined for good.
let interpreterOffered = false;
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

// Edits arriving from a Knob drag, applied strictly in order and counted
// while in flight. Both matter: each edit's range was computed against the
// buffer the one before it produced, so applying them out of order writes
// the wrong characters, and a cursor report sent while any are outstanding
// would hand the bridge a buffer older than the source it is editing.
let editQueue: Promise<void> = Promise.resolve();
let editsInFlight = 0;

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
    void offerAsInterpreter(resource, pythonPath);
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
  const host = config(resource).get<string>("host", "localhost");
  const port = config(resource).get<number>("port", 9001);

  // `--no-browser` unconditionally: where the viewport shows up is this
  // extension's call (see `openViewport`), and letting the bridge launch one
  // too is how you end up with two.
  const args = ["--host", host, "--port", String(port), "--no-browser"];
  log.info(`starting bridge: ${pythonPath} -m joint_editor.server ${args.join(" ")} (cwd ${cwd})`);
  const started = new PythonBridge(pythonPath, args, cwd, log, {
    onEdit: applyBufferEdit,
    onDiagnostics: (path, reported) => publishDiagnostics(vscode.Uri.file(path), reported),
    onExit: () => {
      // Only if it is still *the* bridge: a slow death arriving after a
      // replacement is already up must not throw the replacement away.
      if (bridge === started) {
        bridge = undefined;
        originStatus.hide();
      }
    },
  });
  await started.waitUntilReady();
  log.info("bridge ready");
  showOrigin(started.origin, isManaged ? undefined : pythonPath);

  // A new bridge is a new viewer server, and the page in the viewport tab
  // holds a socket to the old one that never reconnects (see `viewportUrl`).
  // Left alone it goes on showing the last frame of a server that is gone -
  // the wrong joint, and a Panel whose Knobs post into nothing. So the next
  // Run re-points the tab, which `openViewport` does by reusing it rather
  // than opening a second.
  viewportOpened = false;
  bridge = started;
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
  originStatus.text = `$(package) compas_timber ${origin.summary}`;
  originStatus.tooltip = [
    `Joint Editor Runs import compas_timber ${origin.summary}`,
    `from ${origin.location ?? "nowhere - it is not installed"}`,
    origin.source ? `(${origin.source})` : "",
    customPython ? `in ${customPython}, the Custom Environment` : "in Joint Editor's Managed Environment",
  ]
    .filter(Boolean)
    .join("\n");
  originStatus.show();
}

function rerunActive(): void {
  const active = vscode.window.activeTextEditor;
  if (active) {
    scheduleModuleRun(active.document);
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
    rerunActive();
  } else if (picked === "Show Log") {
    log.show();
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
 * Offers, once, to make the Managed Environment the workspace's selected
 * interpreter - but only where the selected one cannot find `compas_timber`,
 * which is when Pylance leaves the developer's joint covered in unresolved
 * imports while it runs fine. A `compas_timber` developer whose interpreter
 * has their own checkout is never asked to give it up.
 */
async function offerAsInterpreter(resource: vscode.Uri, managedPython: string): Promise<void> {
  if (interpreterOffered || workspaceState.get(INTERPRETER_OFFER_KEY) === "never") {
    return;
  }
  interpreterOffered = true;
  const selected = await selectedInterpreter(resource);
  if (selected === managedPython || (await findsCompasTimber(selected, log))) {
    return;
  }
  const picked = await vscode.window.showInformationMessage(
    "Joint Editor runs your joints in its own Python environment. The interpreter VS Code has selected has no " +
      "compas_timber, so the imports in a Joint Module will not resolve in the editor. Select Joint Editor's " +
      "environment for this workspace?",
    "Select It",
    "Not Now",
    "Don't Ask Again",
  );
  if (picked === "Select It") {
    await selectInterpreter(managedPython, resource);
    log.info(`selected the managed environment's interpreter, ${managedPython}`);
  } else if (picked === "Don't Ask Again") {
    await workspaceState.update(INTERPRETER_OFFER_KEY, "never");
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

/**
 * Scaffolds the Starter at `target` and opens it - which is all it takes for
 * the first Run, since opening a Joint Module Runs it.
 *
 * Which files, what the class is called and whether it is safe to write are
 * all `joint-editor new`'s call (ADR-0005); this only picks the place and
 * opens what comes back. In particular, a save dialog's "replace?" is not a
 * licence to overwrite: the Python side refuses an existing module or
 * Fixture regardless, and that refusal is what reaches the developer.
 */
async function newJointAt(target: vscode.Uri): Promise<void> {
  let pythonPath: string;
  try {
    ({ pythonPath } = await pythonForRuns(target));
  } catch {
    return; // already reported
  }

  const args = ["-m", "joint_editor.cli", "new", target.fsPath, "--fixture-suffix", fixtureSuffix(target)];
  log.info(`scaffolding a Starter: ${pythonPath} ${args.join(" ")}`);
  const outcome = await new Promise<{ code: number | null; stdout: string; stderr: string }>((resolve) => {
    cp.execFile(pythonPath, args, { cwd: path.dirname(target.fsPath) }, (error, stdout, stderr) => {
      resolve({ code: error ? (typeof error.code === "number" ? error.code : null) : 0, stdout, stderr });
    });
  });

  if (outcome.code !== 0) {
    const reason = outcome.stderr.trim().replace(/^error: /, "") || `exited with code ${outcome.code}`;
    log.warn(`scaffolding failed: ${reason}`);
    void vscode.window.showErrorMessage(`Joint Editor: ${reason}`);
    return;
  }

  const [modulePath] = outcome.stdout.trim().split(/\r?\n/);
  const document = await vscode.workspace.openTextDocument(vscode.Uri.file(modulePath));
  await vscode.window.showTextDocument(document);
}

function viewportUrl(resource: vscode.Uri): string {
  const host = config(resource).get<string>("host", "localhost");
  const port = config(resource).get<number>("port", 9001);
  // The cache-buster is load-bearing, not hygiene: the viewer page holds a
  // WebSocket that does not reconnect once its server goes away, and a
  // bridge restart is a new server. Opening the same URL string reuses the
  // existing Simple Browser tab as-is - a dead socket, an empty scene - so
  // each open asks for a URL the tab has not seen and therefore reloads.
  return `http://${host}:${port}/?ws_host=${host}&ws_port=${port}&t=${Date.now()}`;
}

/**
 * The URL without the per-open cache-buster: what a reopen matches against
 * to find the tab it already has, rather than opening another one.
 */
function viewportOrigin(resource: vscode.Uri): string {
  const host = config(resource).get<string>("host", "localhost");
  const port = config(resource).get<number>("port", 9001);
  return `http://${host}:${port}/`;
}

// VS Code's integrated browser. Absent on builds that predate it, which is
// what the probe in `openViewport` is for.
const INTEGRATED_BROWSER_OPEN = "workbench.action.browser.open";

type ViewportLocation = "editor" | "browser" | "none";

function viewportLocation(resource: vscode.Uri): ViewportLocation {
  return config(resource).get<ViewportLocation>("viewportLocation", "editor");
}

/**
 * Shows the viewport where `jointEditor.viewportLocation` says, so exactly
 * one opens. The bridge is always started with `--no-browser`, because a
 * window launching from the Python side as well is a second viewport for
 * the same Run - this function is the only thing that opens one.
 *
 * In an editor tab this is a browser VS Code itself provides, showing the
 * same `compas_threejs` page an external browser would load, docked beside
 * the code. Not a webview of our own, which is out of scope for v1
 * (docs/v1-scope.md, ADR-0010).
 */
async function openViewport(resource: vscode.Uri): Promise<void> {
  const location = viewportLocation(resource);
  if (location === "none") {
    return;
  }

  const url = viewportUrl(resource);
  if (location === "browser") {
    await vscode.env.openExternal(vscode.Uri.parse(url));
    log.info(`viewport opened in a browser at ${url}`);
    return;
  }

  // Whoever we hand the URL to gets the focus with it, and the first Run
  // happens while the developer is typing - so put the cursor back where it
  // was, or the next few keystrokes land in a browser tab.
  const typing = vscode.window.activeTextEditor;

  // VS Code's own integrated browser, on the builds that have it. We ask for
  // it by name rather than through Simple Browser, which on those builds is
  // a forwarder to this very command and drops the placement on the way -
  // the reason the viewport used to land on top of the code. `openToSide`
  // puts it in the dedicated side group, and `reuseUrlFilter` aims a reopen
  // at the tab already pointed at this host and port instead of stacking a
  // second one beside it.
  if ((await vscode.commands.getCommands(true)).includes(INTEGRATED_BROWSER_OPEN)) {
    await vscode.commands.executeCommand(INTEGRATED_BROWSER_OPEN, {
      url,
      openToSide: true,
      reuseUrlFilter: viewportOrigin(resource),
    });
  } else {
    // Simple Browser registers its commands on activation, so an unprompted
    // `getCommands` would report `api.open` missing purely because nothing
    // had used it yet - and we would fall back every time, losing the
    // column. Activating first makes the probe mean what it says. Probing
    // rather than try/catch because `api.open` rejecting *after* opening a
    // tab would have the fallback open a second one.
    const simpleBrowser = vscode.extensions.getExtension("vscode.simple-browser");
    if (simpleBrowser && !simpleBrowser.isActive) {
      await simpleBrowser.activate();
    }

    if ((await vscode.commands.getCommands(true)).includes("simpleBrowser.api.open")) {
      await vscode.commands.executeCommand("simpleBrowser.api.open", vscode.Uri.parse(url), {
        viewColumn: vscode.ViewColumn.Beside,
        preserveFocus: true,
      });
    } else {
      // Older builds expose only the untyped command, which takes no column.
      await vscode.commands.executeCommand("simpleBrowser.show", url);
    }
  }

  if (typing && typing !== vscode.window.activeTextEditor) {
    await vscode.window.showTextDocument(typing.document, {
      viewColumn: typing.viewColumn,
      selection: typing.selection,
    });
  }
  log.info(`viewport opened beside the editor at ${url}`);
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
 * says, with nothing left to save or commit.
 *
 * The bridge decided the range and the text (ADR-0005); this queues it
 * behind whatever is already going in, because `applyEdit` is asynchronous
 * and a drag produces one of these every 60 ms.
 */
function applyBufferEdit(edit: BufferEdit): void {
  editsInFlight += 1;
  editQueue = editQueue
    .then(async () => {
      const document = vscode.workspace.textDocuments.find((doc) => doc.uri.fsPath === edit.path);
      if (!document || edit.line - 1 >= document.lineCount) {
        // The module was closed mid-drag, or the buffer has moved on past
        // what the bridge was editing. Dropping it is safe: the bridge holds
        // the value, and the next Run is what reconciles the two.
        return;
      }
      const workspaceEdit = new vscode.WorkspaceEdit();
      const line = edit.line - 1;
      workspaceEdit.replace(document.uri, new vscode.Range(line, edit.start, line, edit.end), edit.text);
      await vscode.workspace.applyEdit(workspaceEdit);
    })
    .catch((error: Error) => {
      log.warn(`could not apply a knob edit to ${edit.path}: ${error.message}`);
    })
    .finally(() => {
      editsInFlight -= 1;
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
        line: active.selection.active.line + 1,
      })
      .catch((error: Error) => log.debug(`cursor report failed: ${error.message}`));
  }, CURSOR_DEBOUNCE_MS);
}

async function triggerRun(moduleUri: vscode.Uri, moduleSource: string, fixturePath: string): Promise<void> {
  try {
    const activeBridge = await ensureBridge(moduleUri);
    const fuseSeconds = config(moduleUri).get<number>("ghostFuseSeconds", 1);
    const response = await activeBridge.run({
      modulePath: moduleUri.fsPath,
      moduleSource,
      fixturePath,
      fuseSeconds,
    });

    publishDiagnostics(moduleUri, response.diagnostics);

    // Only after a Run has come back, never on bridge start: the viewport
    // server is what the bridge brings up, so opening any earlier points
    // the tab at a port with nothing on it.
    if (!viewportOpened) {
      viewportOpened = true;
      await openViewport(moduleUri);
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
    void triggerRun(document.uri, document.getText(), fixturePathForModule(document.uri, suffix));
  }, debounceMs);
  debounceTimers.set(key, timer);
}

async function runForFixtureSave(fixtureDocument: vscode.TextDocument): Promise<void> {
  const suffix = fixtureSuffix(fixtureDocument.uri);
  const moduleUri = moduleUriForFixture(fixtureDocument.uri, suffix);
  if (!moduleUri) {
    return;
  }

  const openModuleDocument = vscode.workspace.textDocuments.find((doc) => doc.uri.toString() === moduleUri.toString());
  const moduleSource = openModuleDocument
    ? openModuleDocument.getText()
    : await fs.promises.readFile(moduleUri.fsPath, "utf8");
  await triggerRun(moduleUri, moduleSource, fixtureDocument.uri.fsPath);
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
  diagnostics = vscode.languages.createDiagnosticCollection("jointEditor");
  extensionUri = context.extensionUri;
  jointModules = new JointModules(log, extensionUri, context.extensionMode === vscode.ExtensionMode.Development);
  managed = new ManagedEnvironment(context.globalStorageUri, extensionUri, log);
  workspaceState = context.workspaceState;
  originStatus = vscode.window.createStatusBarItem("jointEditor.compasTimber", vscode.StatusBarAlignment.Right, 100);
  originStatus.name = "Joint Editor: compas_timber";
  originStatus.command = "jointEditor.showLog";
  context.subscriptions.push(log, diagnostics, originStatus);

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
      if (event.affectsConfiguration("jointEditor.environment") || event.affectsConfiguration("jointEditor.pythonPath")) {
        log.info("environment settings changed; restarting the bridge");
        restartBridge();
        rerunActive();
      }
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.newJoint", async () => {
      // Beside whatever is open, so a second joint lands next to the first;
      // otherwise at the workspace root.
      const editor = vscode.window.activeTextEditor;
      const near =
        editor && editor.document.uri.scheme === "file"
          ? vscode.Uri.file(path.dirname(editor.document.uri.fsPath))
          : vscode.workspace.workspaceFolders?.[0]?.uri;
      const target = await vscode.window.showSaveDialog({
        title: "Joint Editor: New Joint from Starter",
        defaultUri: near ? vscode.Uri.joinPath(near, "my_joint.py") : undefined,
        filters: { "Joint Module": ["py"] },
        saveLabel: "Create Joint",
      });
      if (target) {
        await newJointAt(target);
      }
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("jointEditor.openViewport", async () => {
      const editor = vscode.window.activeTextEditor;
      const resource = editor ? editor.document.uri : vscode.workspace.workspaceFolders?.[0]?.uri;
      if (!resource) {
        void vscode.window.showWarningMessage("Joint Editor: open a Joint Module first.");
        return;
      }
      viewportOpened = true;
      await openViewport(resource);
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

  context.subscriptions.push(
    vscode.workspace.onDidSaveTextDocument((document) => {
      if (document.fileName.endsWith(".json")) {
        void runForFixtureSave(document);
      }
      checkOnSave(document);
    }),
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
