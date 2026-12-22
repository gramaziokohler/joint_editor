/**
 * Which Environment a Joint Module runs in (ADR-0016): the Managed one this
 * extension builds, unless the developer opts into a Custom one - an
 * interpreter of their own, typically holding an editable `compas_timber`.
 *
 * Kept apart from "the interpreter selected in VS Code", which is Pylance's
 * and the Python extension's business and only becomes the Run's when the
 * developer says so. ADR-0005 used to make the two the same thing; that is
 * what let an install into the selected interpreter replace an editable
 * `compas_timber` there.
 */
import * as fs from "fs";
import * as vscode from "vscode";

interface PythonExtensionApi {
  settings: {
    getExecutionDetails(resource?: vscode.Uri): { execCommand: string[] | undefined };
  };
  environments?: {
    updateActiveEnvironmentPath(environment: string, resource?: vscode.WorkspaceFolder | vscode.Uri): Promise<void>;
  };
}

export type RunEnvironment = { kind: "managed" } | { kind: "custom"; pythonPath: string };

/**
 * `${workspaceFolder}` is expanded by VS Code in launch.json and tasks.json,
 * but not in arbitrary settings - so a setting that wants to name a path
 * relative to the workspace has to do it here.
 */
export function expandWorkspaceFolder(value: string, resource: vscode.Uri): string {
  const folder = vscode.workspace.getWorkspaceFolder(resource);
  if (!folder) {
    return value;
  }
  return value.replace(/\$\{workspaceFolder\}/g, folder.uri.fsPath);
}

// The Python Environments extension owns the selection only where the Python
// extension hands it over (see `environmentsOwnSelection`); the Python
// extension's `updateActiveEnvironmentPath` then changes nothing. Installed
// but not handed it, it still shows the status bar's interpreter item, while
// Pylance follows the Python extension's own selection.
interface PythonEnvironmentsApi {
  resolveEnvironment(context: vscode.Uri): Promise<object | undefined>;
  getEnvironment(scope: vscode.Uri): Promise<{ execInfo?: { run?: { executable?: string } } } | undefined>;
  setEnvironment(scope: vscode.Uri, environment: object): Promise<void>;
}

async function pythonEnvironmentsApi(): Promise<PythonEnvironmentsApi | undefined> {
  const extension = vscode.extensions.getExtension<PythonEnvironmentsApi>("ms-python.vscode-python-envs");
  if (!extension) {
    return undefined;
  }
  return extension.isActive ? extension.exports : await extension.activate();
}

/**
 * The Python extension's own test (`useEnvExtension()`): the setting is off by
 * default, and turned on for some users by experiment.
 */
function environmentsOwnSelection(): boolean {
  return (
    vscode.extensions.getExtension("ms-python.vscode-python-envs") !== undefined &&
    vscode.workspace.getConfiguration("python").get<boolean>("useEnvironmentsExtension", false)
  );
}

async function pythonExtensionApi(): Promise<PythonExtensionApi | undefined> {
  const extension = vscode.extensions.getExtension<PythonExtensionApi>("ms-python.python");
  if (!extension) {
    return undefined;
  }
  return extension.isActive ? extension.exports : await extension.activate();
}

/** The interpreter the Python extension has selected for `resource`. */
export async function selectedInterpreter(resource: vscode.Uri): Promise<string> {
  // Where the Environments extension owns it, the Python extension's own record can be stale.
  const fromEnvs = environmentsOwnSelection()
    ? (await (await pythonEnvironmentsApi())?.getEnvironment(resource))?.execInfo?.run?.executable
    : undefined;
  if (fromEnvs) {
    return fromEnvs;
  }
  const execCommand = (await pythonExtensionApi())?.settings?.getExecutionDetails?.(resource)?.execCommand;
  if (execCommand && execCommand.length > 0) {
    return execCommand[0];
  }
  const configured = vscode.workspace.getConfiguration("python", resource).get<string>("defaultInterpreterPath");
  return configured || "python3";
}

/**
 * Makes `pythonPath` the selected interpreter for `resource`'s workspace, so
 * Pylance resolves imports against the same environment the Runs use.
 */
export async function selectInterpreter(pythonPath: string, resource: vscode.Uri): Promise<void> {
  const folder = vscode.workspace.getWorkspaceFolder(resource);
  const envs = await pythonEnvironmentsApi();
  const resolved = await envs?.resolveEnvironment(vscode.Uri.file(pythonPath));
  if (envs && resolved) {
    // Its status bar item shows this whether or not it owns the selection.
    await envs.setEnvironment(folder?.uri ?? resource, resolved);
    if (environmentsOwnSelection()) {
      return;
    }
  }
  const environments = (await pythonExtensionApi())?.environments;
  if (environments) {
    await environments.updateActiveEnvironmentPath(pythonPath, folder ?? resource);
    return;
  }
  await vscode.workspace
    .getConfiguration("python", resource)
    .update(
      "defaultInterpreterPath",
      pythonPath,
      folder ? vscode.ConfigurationTarget.WorkspaceFolder : vscode.ConfigurationTarget.Global,
    );
}

/** A virtual environment's `bin/python`, as shared settings name it, is `Scripts/python.exe` on Windows. */
function onThisPlatform(pythonPath: string): string {
  if (process.platform !== "win32" || fs.existsSync(pythonPath)) {
    return pythonPath;
  }
  const here = pythonPath.replace(/[\\/]bin[\\/]python3?$/, "\\Scripts\\python.exe");
  return fs.existsSync(here) ? here : pythonPath;
}

export function runEnvironment(resource: vscode.Uri): Promise<RunEnvironment> {
  const config = vscode.workspace.getConfiguration("jointEditor", resource);
  if (config.get<string>("environment", "managed") !== "custom") {
    return Promise.resolve({ kind: "managed" });
  }
  // Named outright, or else whatever VS Code has selected. The setting is
  // also the escape hatch for a window where the Python extension cannot
  // resolve an interpreter at all - one with no folder open, usually.
  const named = config.get<string>("pythonPath");
  if (named) {
    return Promise.resolve({ kind: "custom", pythonPath: onThisPlatform(expandWorkspaceFolder(named, resource)) });
  }
  return selectedInterpreter(resource).then((pythonPath) => ({ kind: "custom", pythonPath }));
}
