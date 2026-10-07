/**
 * Naming convention that pairs a Joint Module with its Fixture, in both
 * directions: `my_joint.py` <-> `my_joint<suffix>` (default suffix
 * `.fixture.json`, configurable via `jointEditor.fixtureSuffix`). A paired
 * Fixture is an override, not a precondition: a Joint Module without one
 * runs against a Stock Fixture (ADR-0015), and whether a file is a Joint
 * Module at all is `jointModules.ts`'s question.
 */
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";

export function fixturePathForModule(moduleUri: vscode.Uri, suffix: string): string {
  const dir = path.dirname(moduleUri.fsPath);
  const stem = path.basename(moduleUri.fsPath, ".py");
  return path.join(dir, `${stem}${suffix}`);
}

export function hasPairedFixture(moduleUri: vscode.Uri, suffix: string): boolean {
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
