/**
 * The viewport's viewer: compas_threejs_ts, with this tool's plugins.
 * Bundled with its own three and vue into media/viewer/ by esbuild.mjs.
 */
import "@compas-dev/compas-threejs-ts/style.css";

import type { CompasViewer, CompasViewerOptions, PluginViewer } from "@compas-dev/compas-threejs-ts";
import { createViewer as createCompasViewer, definePlugin } from "@compas-dev/compas-threejs-ts";

import { arrange } from "./arrange";
import { labels } from "./labels";
import { section } from "./section";
import { timeline } from "./timeline";

// The plugin API is the one that can render to an image; a plugin is how to get hold of it.
let plugged: PluginViewer | undefined;
const capture = definePlugin({
  name: "capture",
  setup(viewer) {
    plugged = viewer;
    return () => {
      plugged = undefined;
    };
  },
});

export function createViewer(container: HTMLElement, options: CompasViewerOptions = {}): CompasViewer {
  return createCompasViewer(container, { ...options, plugins: [arrange, section, labels, timeline, capture, ...(options.plugins ?? [])] });
}

/** The current view as a PNG, base64-encoded: an agent's `snapshot()` (ADR-0018). */
export function snapshot(): string {
  if (!plugged) {
    throw new Error("the viewer is not ready");
  }
  return plugged.captureImage().toDataURL("image/png").split(",")[1];
}
