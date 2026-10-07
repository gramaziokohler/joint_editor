/**
 * Which open Python files are Joint Modules (ADR-0015) - asked of
 * `joint_editor.outline`, never decided here. It used to be "has a Fixture
 * beside it", which this side could check on its own; "defines a `Joint`
 * subclass" is a question about Python source, and per ADR-0005 the answer
 * belongs to the Python half.
 *
 * Asked once per file when it opens, and again when it is saved while not
 * yet one - so a module becomes a Joint Module the moment it gains a joint,
 * without a process per keystroke. Once a Joint Module, always one for the
 * session: a module whose class was just deleted is better told so by a Run
 * than quietly dropped.
 *
 * `joint_editor.outline` imports nothing beyond the standard library, which
 * is what lets it run from the wheel the .vsix carries, in any interpreter -
 * including one without `joint_editor`, where it is exactly what decides
 * whether this file is worth offering the install for.
 */
import * as cp from "child_process";
import * as vscode from "vscode";
import { hasPairedFixture } from "./fixtures";
import { Logger } from "./log";
import { bundledWheels } from "./pythonPackage";

// Puts the bundled wheel ahead of anything installed, so the answer is this
// extension's version's answer. A pure-Python wheel is a zip `zipimport`
// reads as it stands.
const FROM_WHEEL = [
  "import runpy, sys",
  "sys.path.insert(0, sys.argv[1])",
  "runpy.run_module('joint_editor.outline', run_name='__main__')",
].join("; ");

interface OutlineAnswer {
  joint_module: boolean;
}

export class JointModules {
  private readonly answers = new Map<string, boolean>();

  /**
   * `useInterpreterCopy` is for the F5 host, where the extension's `vendor/`
   * can hold wheels older than the source being worked on - the selected
   * interpreter's editable install is the current one there.
   */
  constructor(
    private readonly log: Logger,
    private readonly extensionUri: vscode.Uri,
    private readonly useInterpreterCopy: boolean,
  ) {}

  /** The answer last given for `document`, if it has been asked. */
  known(document: vscode.TextDocument): boolean | undefined {
    return this.answers.get(document.uri.toString());
  }

  forget(document: vscode.TextDocument): void {
    this.answers.delete(document.uri.toString());
  }

  /** Asks whether `document` is a Joint Module, and remembers the answer. */
  async check(document: vscode.TextDocument, pythonPath: string, fixtureSuffix: string): Promise<boolean> {
    const key = document.uri.toString();
    if (this.answers.get(key)) {
      return true;
    }
    // A Fixture beside it settles it without a process: nobody pairs one
    // with a module that is not a joint.
    const answer = hasPairedFixture(document.uri, fixtureSuffix) || (await this.ask(document, pythonPath));
    this.answers.set(key, answer);
    return answer;
  }

  private ask(document: vscode.TextDocument, pythonPath: string): Promise<boolean> {
    const [wheel] = bundledWheels(this.extensionUri).filter((path) => /[\\/]joint_editor-[^\\/]*\.whl$/.test(path));
    const args = wheel && !this.useInterpreterCopy ? ["-c", FROM_WHEEL, wheel] : ["-m", "joint_editor.outline"];

    return new Promise((resolve) => {
      const child = cp.execFile(pythonPath, args, { timeout: 10_000 }, (error, stdout, stderr) => {
        if (error) {
          // Not a Joint Module as far as anyone can tell - but said, since
          // this is the silence ADR-0015 exists to end.
          this.log.warn(`could not tell whether ${document.uri.fsPath} is a Joint Module: ${stderr.trim() || error.message}`);
          resolve(false);
          return;
        }
        try {
          resolve(Boolean((JSON.parse(stdout) as OutlineAnswer).joint_module));
        } catch {
          this.log.warn(`unreadable answer from joint_editor.outline: ${stdout}`);
          resolve(false);
        }
      });
      child.stdin?.end(document.getText());
    });
  }
}
