// Bundles the extension into one file, `ws` included - the .vsix ships no
// node_modules - and the webview's viewer, three and vue included, into
// media/viewer. Also copies the Panel's overlay out of the Python package,
// its one source, into the media the webview loads (ADR-0017).
import * as esbuild from "esbuild";
import { execSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, readFileSync, rmSync } from "node:fs";
import * as sfc from "vue/compiler-sfc";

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

// The panels are single-file components with `<script setup>` and no `<style>`: Vue's own compiler
// makes one module of each, so this is all the plugin they need.
const vue = {
  name: "vue",
  setup(build) {
    build.onLoad({ filter: /\.vue$/ }, ({ path }) => {
      const { descriptor, errors } = sfc.parse(readFileSync(path, "utf8"), { filename: path });
      if (errors.length) return { errors: errors.map(({ message }) => ({ text: message, location: { file: path } })) };
      const id = createHash("sha256").update(path).digest("hex").slice(0, 8);
      const { content } = sfc.compileScript(descriptor, { id, inlineTemplate: true });
      return { contents: content, loader: "ts" };
    });
  },
};

const viewer = {
  plugins: [vue],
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
