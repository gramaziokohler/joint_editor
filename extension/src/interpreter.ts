/**
 * The Worker must inherit the interpreter selected in VS Code (PRD user
 * story 6, ADR-0005) - not a pinned or bundled one - so it runs against the
 * developer's own working copy of `compas_timber`. The Python extension
 * (`ms-python.python`) already owns interpreter selection; this just reads
 * its choice rather than inventing a second one.
 */
import * as vscode from "vscode";

interface PythonExtensionApi {
  settings: {
    getExecutionDetails(resource?: vscode.Uri): { execCommand: string[] | undefined };
  };
}

/**
 * `${workspaceFolder}` is expanded by VS Code in launch.json and tasks.json,
 * but not in arbitrary settings - so a setting that wants to name a path
 * relative to the workspace has to do it here.
 */
function expandWorkspaceFolder(value: string, resource: vscode.Uri): string {
  const folder = vscode.workspace.getWorkspaceFolder(resource);
  if (!folder) {
    return value;
  }
  return value.replace(/\$\{workspaceFolder\}/g, folder.uri.fsPath);
}

export async function resolvePythonPath(resource: vscode.Uri): Promise<string> {
  // An explicit override wins over everything. The Python extension cannot
  // always resolve an interpreter - a window with no folder open being the
  // usual case - and without an escape hatch there is then no way to tell
  // the bridge which Python to use, and no diagnosis for why it won't start.
  const override = vscode.workspace.getConfiguration("jointEditor", resource).get<string>("pythonPath");
  if (override) {
    return expandWorkspaceFolder(override, resource);
  }

  const pythonExtension = vscode.extensions.getExtension<PythonExtensionApi>("ms-python.python");
  if (pythonExtension) {
    const api = pythonExtension.isActive ? pythonExtension.exports : await pythonExtension.activate();
    const execCommand = api?.settings?.getExecutionDetails?.(resource)?.execCommand;
    if (execCommand && execCommand.length > 0) {
      return execCommand[0];
    }
  }

  const configured = vscode.workspace.getConfiguration("python", resource).get<string>("defaultInterpreterPath");
  if (configured) {
    return configured;
  }

  return "python3";
}
