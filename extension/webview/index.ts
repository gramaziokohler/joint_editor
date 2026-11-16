/**
 * The viewport's viewer: compas_threejs_ts, with this tool's plugins.
 * Bundled with its own three and vue into media/viewer/ by esbuild.mjs.
 */
import "@compas-dev/compas-threejs-ts/style.css";

import type { CompasViewer, CompasViewerOptions } from "@compas-dev/compas-threejs-ts";
import { createViewer as createCompasViewer } from "@compas-dev/compas-threejs-ts";

import { arrange } from "./arrange";
import { section } from "./section";

export function createViewer(container: HTMLElement, options: CompasViewerOptions = {}): CompasViewer {
  return createCompasViewer(container, { ...options, plugins: [arrange, section, ...(options.plugins ?? [])] });
}
