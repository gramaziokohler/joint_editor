/**
 * The .vsix carries the Python half as wheels (scripts/vendor-wheels.mjs),
 * because an installed extension has no repository behind it - and without
 * `joint_editor` in the interpreter it selects, there is no bridge, no
 * Worker and no viewport, only a silence this module exists to break.
 *
 * The wheels are installed *into the interpreter VS Code has selected*,
 * never into one of ours: ADR-0005 is that a Joint Module runs against the
 * developer's own working copy of `compas_timber`, and an interpreter we
 * shipped would be a different `compas_timber`.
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
 * Installs the wheels the .vsix carries into `pythonPath`.
 *
 * Both wheels go in one command, so pip satisfies `joint-editor-debug` from
 * the file beside it rather than looking for a name no index carries. The
 * rest of the dependency tree does come off the network - `compas_timber`
 * from git (ADR-0009), which is the slow part and the part that needs `git`
 * on the machine.
 */
export async function installBundledWheels(
  pythonPath: string,
  extensionUri: vscode.Uri,
  log: Logger,
): Promise<void> {
  const wheels = bundledWheels(extensionUri);
  if (wheels.length === 0) {
    throw new Error("this build of the extension carries no wheels - run `npm run package` to make one that does");
  }

  // A venv made by `uv venv` - which is what this project's own README tells
  // you to make - has no pip in it at all. So ask, and fall back to uv,
  // which can install into an interpreter it did not create.
  const pip = await attempt(pythonPath, ["-m", "pip", "--version"], log);
  const [command, args] =
    pip.code === 0
      ? [pythonPath, ["-m", "pip", "install", "--upgrade", ...wheels]]
      : ["uv", ["pip", "install", "--python", pythonPath, "--upgrade", ...wheels]];

  log.info(`installing the Python half: ${command} ${args.join(" ")}`);
  const installed = await attempt(command, args, log);
  if (installed.spawnFailed && command === "uv") {
    throw new Error(
      `${pythonPath} has no pip, and uv is not on PATH either - so there is nothing here that can install into it. ` +
        "Install uv (https://docs.astral.sh/uv/), or select an interpreter that has pip.",
    );
  }
  if (installed.code !== 0) {
    log.error(`install failed:\n${installed.output}`);
    throw new Error(installed.output.split("\n").slice(-3).join(" ").trim() || "the install command failed");
  }
  log.info(`installed:\n${installed.output}`);
}
