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
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { fixturePathForModule, isJointModule, moduleUriForFixture } from "./fixtures";
import { resolvePythonPath } from "./interpreter";
import { Logger, installConsoleCapture, resolveLogFilePath, shouldCaptureConsole } from "./log";
import { PythonBridge } from "./pythonBridge";

let log: Logger;
let diagnostics: vscode.DiagnosticCollection;
let bridge: PythonBridge | undefined;
let bridgeStarting: Promise<PythonBridge> | undefined;
let viewportOpened = false;
const debounceTimers = new Map<string, ReturnType<typeof setTimeout>>();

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

async function startBridge(resource: vscode.Uri): Promise<PythonBridge> {
  const pythonPath = await resolvePythonPath(resource);
  const workspaceFolder = vscode.workspace.getWorkspaceFolder(resource);
  const cwd = workspaceFolder ? workspaceFolder.uri.fsPath : path.dirname(resource.fsPath);
  const host = config(resource).get<string>("host", "localhost");
  const port = config(resource).get<number>("port", 9001);

  // `--no-browser` unconditionally: where the viewport shows up is this
  // extension's call (see `openViewport`), and letting the bridge launch one
  // too is how you end up with two.
  const args = ["--host", host, "--port", String(port), "--no-browser"];
  log.info(`starting bridge: ${pythonPath} -m joint_editor.server ${args.join(" ")} (cwd ${cwd})`);
  const started = new PythonBridge(pythonPath, args, cwd, log);
  await started.waitUntilReady();
  log.info("bridge ready");
  bridge = started;
  return started;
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
 * In an editor tab this is VS Code's built-in Simple Browser: the same
 * `compas_threejs` page a browser would load, docked beside the code. Not
 * the integrated webview, which is out of scope for v1 (docs/v1-scope.md,
 * ADR-0010).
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

  // Simple Browser registers its commands on activation, so an unprompted
  // `getCommands` would report `api.open` missing purely because nothing had
  // used it yet - and we would fall back every time, losing the column.
  // Activating first makes the probe mean what it says. Probing rather than
  // try/catch because `api.open` rejecting *after* opening a tab would have
  // the fallback open a second one.
  const simpleBrowser = vscode.extensions.getExtension("vscode.simple-browser");
  if (simpleBrowser && !simpleBrowser.isActive) {
    await simpleBrowser.activate();
  }

  const commands = await vscode.commands.getCommands(true);
  if (commands.includes("simpleBrowser.api.open")) {
    await vscode.commands.executeCommand("simpleBrowser.api.open", vscode.Uri.parse(url), {
      viewColumn: vscode.ViewColumn.Beside,
      preserveFocus: true,
    });
  } else {
    // Older builds expose only the untyped command, which takes no column.
    await vscode.commands.executeCommand("simpleBrowser.show", url);
  }
  log.info(`viewport opened beside the editor at ${url}`);
}

function severityFor(severity: string): vscode.DiagnosticSeverity {
  return severity === "error" ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning;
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

    const vsDiagnostics = response.diagnostics.map((diagnostic) => {
      const zeroBasedLine = diagnostic.line !== null ? Math.max(0, diagnostic.line - 1) : 0;
      const range = new vscode.Range(zeroBasedLine, 0, zeroBasedLine, Number.MAX_SAFE_INTEGER);
      const vsDiagnostic = new vscode.Diagnostic(range, diagnostic.message, severityFor(diagnostic.severity));
      vsDiagnostic.source = "joint-editor";
      return vsDiagnostic;
    });
    diagnostics.set(moduleUri, vsDiagnostics);

    // Only after a Run has come back, never on bridge start: the viewport
    // server is what the bridge brings up, so opening any earlier points
    // the tab at a port with nothing on it.
    if (!viewportOpened) {
      viewportOpened = true;
      await openViewport(moduleUri);
    }
  } catch (error) {
    log.error(`Run failed: ${(error as Error).message}`);
  }
}

function scheduleModuleRun(document: vscode.TextDocument): void {
  const suffix = fixtureSuffix(document.uri);
  if (!isJointModule(document.uri, suffix)) {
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
function runOnOpenIfJointModule(document: vscode.TextDocument): void {
  if (document.languageId !== "python") {
    return;
  }
  const suffix = fixtureSuffix(document.uri);
  if (!isJointModule(document.uri, suffix)) {
    return;
  }
  void triggerRun(document.uri, document.getText(), fixturePathForModule(document.uri, suffix));
}

export function activate(context: vscode.ExtensionContext): void {
  log = new Logger("Joint Editor");
  const resource = vscode.workspace.workspaceFolders?.[0]?.uri;
  const logFilePath = resolveLogFilePath(resource);
  if (logFilePath) {
    log.openFile(logFilePath);
  }
  diagnostics = vscode.languages.createDiagnosticCollection("jointEditor");
  context.subscriptions.push(log, diagnostics);

  // Before anything else this activation does, so that the console lines it
  // provokes are captured too.
  if (shouldCaptureConsole(resource)) {
    context.subscriptions.push(installConsoleCapture(log));
  }

  log.info(`activated (extension ${context.extension.packageJSON.version})`);

  // A Joint Module already open when the extension activates should get a
  // viewport too, not only ones opened or edited from this point on.
  for (const document of vscode.workspace.textDocuments) {
    runOnOpenIfJointModule(document);
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((document) => runOnOpenIfJointModule(document)),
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
    vscode.workspace.onDidSaveTextDocument((document) => {
      if (document.fileName.endsWith(".json")) {
        void runForFixtureSave(document);
      }
    }),
  );
}

export function deactivate(): void {
  log?.info("deactivating");
  for (const timer of debounceTimers.values()) {
    clearTimeout(timer);
  }
  debounceTimers.clear();
  bridge?.dispose();
  bridge = undefined;
}
