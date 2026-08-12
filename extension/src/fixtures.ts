/**
 * Naming convention that pairs a Joint Module with its Fixture, in both
 * directions: `my_joint.py` <-> `my_joint<suffix>` (default suffix
 * `.fixture.json`, configurable via `jointEditor.fixtureSuffix`). A module
 * only counts as a Joint Module - and only then gets watched, run, and
 * given a viewport - once a Fixture actually exists beside it; an unrelated
 * Python file in the same workspace is left alone.
 */
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";

export function fixturePathForModule(moduleUri: vscode.Uri, suffix: string): string {
  const dir = path.dirname(moduleUri.fsPath);
  const stem = path.basename(moduleUri.fsPath, ".py");
  return path.join(dir, `${stem}${suffix}`);
}

export function isJointModule(moduleUri: vscode.Uri, suffix: string): boolean {
  return fs.existsSync(fixturePathForModule(moduleUri, suffix));
}

export function moduleUriForFixture(fixtureUri: vscode.Uri, suffix: string): vscode.Uri | undefined {
  const base = path.basename(fixtureUri.fsPath);
  if (!base.endsWith(suffix)) {
    return undefined;
  }
  const stem = base.slice(0, base.length - suffix.length);
  const modulePath = path.join(path.dirname(fixtureUri.fsPath), `${stem}.py`);
  return fs.existsSync(modulePath) ? vscode.Uri.file(modulePath) : undefined;
}
