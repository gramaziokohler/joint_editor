/**
 * The Python half as the .vsix carries it (scripts/vendor-wheels.mjs), and
 * what an interpreter says about whether it can run it.
 *
 * The wheels go into the Managed Environment (managedEnvironment.ts) and are
 * read by `joint_editor.outline` (jointModules.ts) - never installed into an
 * interpreter this extension does not own (ADR-0016). A Custom Environment
 * missing `joint_editor` is reported, not repaired.
 */
import * as cp from "child_process";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { Logger } from "./log";

/**
 * `ready` - the bridge can be spawned. `missing-package` - the interpreter
 * runs, but has no `joint_editor` in it, which is what the wheels are for.
 * `unusable` - the interpreter itself did not run, so installing anything
 * into it is not the answer.
 */
export type InterpreterState = "ready" | "missing-package" | "unusable";

interface Attempt {
  code: number | null;
  output: string;
  spawnFailed: boolean;
}

function attempt(command: string, args: string[], log: Logger): Promise<Attempt> {
  return new Promise((resolve) => {
    const child = cp.spawn(command, args);
    let output = "";
    child.stdout.on("data", (chunk: Buffer) => (output += chunk.toString()));
    child.stderr.on("data", (chunk: Buffer) => (output += chunk.toString()));
    child.on("error", (error) => {
      log.debug(`${command} could not be started: ${error.message}`);
      resolve({ code: null, output: error.message, spawnFailed: true });
    });
    child.on("close", (code) => resolve({ code, output: output.trim(), spawnFailed: false }));
  });
}

export async function interpreterState(pythonPath: string, log: Logger): Promise<InterpreterState> {
  const imported = await attempt(pythonPath, ["-c", "import joint_editor"], log);
  if (imported.code === 0) {
    return "ready";
  }
  if (imported.spawnFailed) {
    return "unusable";
  }
  // A non-zero exit is only evidence about `joint_editor` if the
  // interpreter itself works - otherwise every failure looks like a missing
  // package, and the offered fix is one that cannot help.
  const alive = await attempt(pythonPath, ["-c", "pass"], log);
  if (alive.code !== 0) {
    log.warn(`interpreter ${pythonPath} does not run: ${alive.output}`);
    return "unusable";
  }
  log.info(`interpreter ${pythonPath} has no joint_editor: ${imported.output}`);
  return "missing-package";
}

export function bundledWheels(extensionUri: vscode.Uri): string[] {
  const vendor = path.join(extensionUri.fsPath, "vendor");
  let names: string[];
  try {
    names = fs.readdirSync(vendor);
  } catch {
    return [];
  }
  return names.filter((name) => name.endsWith(".whl")).map((name) => path.join(vendor, name));
}

/**
 * Whether `pythonPath` can find `compas_timber` - which decides whether
 * Pylance, reading that interpreter, can resolve the imports in a Joint
 * Module. Found, not imported: this is asked on a path where nothing else
 * would pay for the import.
 */
export async function findsCompasTimber(pythonPath: string, log: Logger): Promise<boolean> {
  const probe = "import importlib.util, sys; sys.exit(importlib.util.find_spec('compas_timber') is None)";
  return (await attempt(pythonPath, ["-c", probe], log)).code === 0;
}
