// Bundles the extension into one file, `ws` included - the .vsix ships no
// node_modules. Also copies the Panel's overlay out of the Python package,
// its one source, into the media the webview loads (ADR-0017).
import * as esbuild from "esbuild";
import { cpSync, rmSync } from "node:fs";

rmSync("out", { recursive: true, force: true });
rmSync("media/overlay", { recursive: true, force: true });
cpSync("../src/joint_editor/overlay", "media/overlay", { recursive: true });

const options = {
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

if (process.argv.includes("--watch")) {
  await (await esbuild.context(options)).watch();
} else {
  await esbuild.build(options);
}
