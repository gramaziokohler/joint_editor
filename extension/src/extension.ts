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
import { PythonBridge } from "./pythonBridge";

let output: vscode.OutputChannel;
let diagnostics: vscode.DiagnosticCollection;
let bridge: PythonBridge | undefined;
let bridgeStarting: Promise<PythonBridge> | undefined;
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

  output.appendLine(`[joint-editor] starting bridge: ${pythonPath} -m joint_editor.server --host ${host} --port ${port}`);
  const started = new PythonBridge(pythonPath, ["--host", host, "--port", String(port)], cwd, output);
  await started.waitUntilReady();
  bridge = started;
  return started;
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
  } catch (error) {
    output.appendLine(`[joint-editor] Run failed: ${(error as Error).message}`);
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

function openViewportIfJointModule(document: vscode.TextDocument): void {
  if (document.languageId !== "python") {
    return;
  }
  if (isJointModule(document.uri, fixtureSuffix(document.uri))) {
    void ensureBridge(document.uri);
  }
}

export function activate(context: vscode.ExtensionContext): void {
  output = vscode.window.createOutputChannel("Joint Editor");
  diagnostics = vscode.languages.createDiagnosticCollection("jointEditor");
  context.subscriptions.push(output, diagnostics);

  // A Joint Module already open when the extension activates should get a
  // viewport too, not only ones opened or edited from this point on.
  for (const document of vscode.workspace.textDocuments) {
    openViewportIfJointModule(document);
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((document) => openViewportIfJointModule(document)),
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
  for (const timer of debounceTimers.values()) {
    clearTimeout(timer);
  }
  debounceTimers.clear();
  bridge?.dispose();
  bridge = undefined;
}
