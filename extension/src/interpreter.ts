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

export async function resolvePythonPath(resource: vscode.Uri): Promise<string> {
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
