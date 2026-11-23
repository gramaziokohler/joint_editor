// Bundles the extension into one file, `ws` included - the .vsix ships no
// node_modules - and the webview's viewer, three and vue included, into
// media/viewer. Also copies the Panel's overlay out of the Python package,
// its one source, into the media the webview loads (ADR-0017).
import * as esbuild from "esbuild";
import { execSync } from "node:child_process";
import { cpSync, rmSync } from "node:fs";

rmSync("out", { recursive: true, force: true });
rmSync("media/overlay", { recursive: true, force: true });
cpSync("../src/joint_editor/overlay", "media/overlay", { recursive: true });

// Which build this is, since the version stays 0.1.0: the commit, `+dirty` when tracked files had
// uncommitted changes, and the day. Shown in the status bar and logged at startup.
const git = (args) => execSync(`git ${args}`, { encoding: "utf8" }).trim();
const build = `${git("rev-parse --short HEAD")}${git("status --porcelain --untracked-files=no") ? "+dirty" : ""} ${new Date().toISOString().slice(0, 10)}`;

const extension = {
  define: { __JOINT_EDITOR_BUILD__: JSON.stringify(build) },
  entryPoints: ["src/extension.ts"],
  bundle: true,
  external: ["vscode"],
  format: "cjs",
  platform: "node",
  target: "node18",
  outfile: "out/extension.js",
  sourcemap: true,
  logLevel: "info",
};

const viewer = {
  entryPoints: ["webview/index.ts"],
  bundle: true,
  format: "esm",
  platform: "browser",
  target: "es2021",
  outfile: "media/viewer/index.js",
  // Vue's esm-bundler build reads these flags; without them it warns at startup.
  define: { __VUE_OPTIONS_API__: "true", __VUE_PROD_DEVTOOLS__: "false", __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: "false" },
  minify: true,
  logLevel: "info",
};

if (process.argv.includes("--watch")) {
  await Promise.all([extension, viewer].map(async (options) => (await esbuild.context(options)).watch()));
} else {
  await Promise.all([extension, viewer].map((options) => esbuild.build(options)));
}
