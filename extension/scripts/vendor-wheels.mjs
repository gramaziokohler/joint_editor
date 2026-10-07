/**
 * Builds the Python half into `extension/vendor/`, which is what the .vsix
 * carries to build its Managed Environment from (ADR-0016, see
 * src/managedEnvironment.ts):
 *
 * - the two wheels, `joint_editor` and `joint_editor_debug`;
 * - `requirements.txt`, everything else they need, exported from this
 *   repo's `uv.lock` - pinned, hashed, and with `compas_timber` at the
 *   commit the lock holds, so the version a Run uses is this build's;
 * - `environment.json`, the Python version the environment is built on.
 *
 * Wired into `vscode:prepublish`, so a package is never built from wheels
 * left over from an older version: the directory is emptied first, and the
 * two wheels that come out are the two that ship.
 */
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const extensionDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = resolve(extensionDir, "..");
const vendorDir = join(extensionDir, "vendor");

// The workspace members, by the names their pyproject files declare. Both,
// not just `joint-editor`: `joint-editor-debug` resolves through
// `[tool.uv.sources] workspace = true`, which only uv reads - to anything
// else it is a name with no index behind it, so the wheel has to travel.
const packages = ["joint-editor", "joint-editor-debug"];

// The interpreter the Managed Environment is built on. uv fetches it if the
// machine has none, so this is a choice rather than a constraint.
const python = "3.13";

rmSync(vendorDir, { recursive: true, force: true });
mkdirSync(vendorDir, { recursive: true });

for (const name of packages) {
  const result = spawnSync("uv", ["build", "--wheel", "--package", name, "--out-dir", vendorDir], {
    cwd: repoRoot,
    stdio: "inherit",
  });
  if (result.error?.code === "ENOENT") {
    console.error("\nuv is not on PATH, and it is what builds the wheels this package ships.");
    console.error("Install it (https://docs.astral.sh/uv/) and run `npm run package` again.");
    process.exit(1);
  }
  if (result.status !== 0) {
    console.error(`\nbuilding ${name} failed.`);
    process.exit(result.status ?? 1);
  }
}

// uv drops a `.gitignore` of its own in the output directory. Harmless in
// the repo, but it would ride along into the .vsix.
const uvGitignore = join(vendorDir, ".gitignore");
if (existsSync(uvGitignore)) {
  rmSync(uvGitignore);
}

// Everything but the workspace members themselves, whose wheels are above.
// Dev-only dependencies stay out: nothing in a Run needs pytest.
const exported = spawnSync(
  "uv",
  ["export", "--frozen", "--no-dev", "--no-emit-workspace", "--output-file", join(vendorDir, "requirements.txt")],
  { cwd: repoRoot, stdio: ["ignore", "ignore", "inherit"] },
);
if (exported.status !== 0) {
  console.error("\nexporting requirements from uv.lock failed.");
  process.exit(exported.status ?? 1);
}
writeFileSync(join(vendorDir, "environment.json"), JSON.stringify({ python }, null, 2) + "\n");

const wheels = readdirSync(vendorDir).filter((name) => name.endsWith(".whl"));
if (wheels.length !== packages.length) {
  console.error(`\nexpected ${packages.length} wheels in vendor/, found ${wheels.length}: ${wheels.join(", ")}`);
  process.exit(1);
}
console.log(`vendored ${wheels.join(", ")}`);
