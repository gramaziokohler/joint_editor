/**
 * A section plane: cut the scene along X, Y or Z to see inside a joint.
 *
 * A way of looking, like the camera and `arrange`: nothing goes to Python.
 * The plane is placed as a fraction across the scene's bounds, so the slider
 * means the same thing whatever the model's size; flip keeps the other half.
 * It clips the backend's objects only - beams, ref sides, marks - not the
 * viewer's grid or a gizmo, and not labels, which are HTML over the canvas.
 *
 * The plugin API does not hand out the renderer, which local clipping has to
 * be switched on in. An overlay object's `onBeforeRender` is given it, so an
 * empty one rides along in the scene for that, and applies the plane to
 * whatever materials the last Run brought while it is there.
 */
import type { PluginViewer } from "@compas-dev/compas-threejs-ts";
import { definePlugin } from "@compas-dev/compas-threejs-ts";
import * as THREE from "three";
import { h, ref } from "vue";

import { inToolbar } from "./toolbar";

type Axis = "off" | "x" | "y" | "z";
const AXES: Axis[] = ["off", "x", "y", "z"];
const UNIT: Record<Exclude<Axis, "off">, THREE.Vector3> = {
  x: new THREE.Vector3(1, 0, 0),
  y: new THREE.Vector3(0, 1, 0),
  z: new THREE.Vector3(0, 0, 1),
};

const axis = ref<Axis>("off");
const fraction = ref(0.5);
const flipped = ref(false);

const plane = new THREE.Plane();
const ON: THREE.Plane[] = [plane];
const OFF: THREE.Plane[] = [];
let place: () => void = () => {};

function materials(object: THREE.Object3D): THREE.Material[] {
  const found: THREE.Material[] = [];
  object.traverse((child) => {
    const material = (child as THREE.Mesh).material;
    if (material) found.push(...[material].flat());
  });
  return found;
}

function installSection(viewer: PluginViewer): () => void {
  const { three } = viewer;

  // Keeps the part of the scene on the plane's positive side: below the cut, or above it once flipped.
  place = () => {
    if (axis.value === "off") return;
    const bounds = new THREE.Box3();
    for (const { object } of three.objects()) bounds.expandByObject(object);
    if (bounds.isEmpty()) return;
    const unit = UNIT[axis.value];
    const low = bounds.min.dot(unit);
    const high = bounds.max.dot(unit);
    const at = low + (high - low) * fraction.value;
    const normal = unit.clone().multiplyScalar(flipped.value ? 1 : -1);
    plane.setFromNormalAndCoplanarPoint(normal, unit.clone().multiplyScalar(at));
  };

  const hook = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial());
  hook.frustumCulled = false;
  hook.onBeforeRender = (renderer) => {
    renderer.localClippingEnabled = true;
    const planes = axis.value === "off" ? OFF : ON;
    for (const { object } of three.objects()) {
      for (const material of materials(object)) {
        if (material.clippingPlanes === planes) continue;
        material.clippingPlanes = planes;
        material.needsUpdate = true;
      }
    }
  };
  const removeHook = three.addOverlay(hook);

  return () => {
    removeHook();
    hook.geometry.dispose();
    (hook.material as THREE.Material).dispose();
  };
}

// Drawn with the overlay's own classes, so the axis is the same segmented control as Render's.
const SectionBar = inToolbar(() => {
  const segment = (label: string, pressed: boolean, title: string, onClick: () => void) =>
    h("button", { type: "button", class: "je-segment", "aria-pressed": String(pressed), title, onClick }, label);
  const on = axis.value !== "off";
  return h("div", { class: "je-element je-choice je-section" }, [
    h("span", { class: "je-label" }, "Section"),
    h(
      "div",
      { class: "je-segments", role: "group", "aria-label": "Section axis" },
      AXES.map((name) =>
        segment(name, axis.value === name, name === "off" ? "No section" : `Cut across ${name.toUpperCase()}`, () => {
          axis.value = name;
          place();
        }),
      ),
    ),
    on
      ? h("input", {
          type: "range",
          class: "je-range",
          min: 0,
          max: 1,
          step: 0.005,
          value: fraction.value,
          style: { "--je-fill": `${fraction.value * 100}%` },
          title: "Where the cut is, across the model",
          "aria-label": "Section position",
          onInput: (event: Event) => {
            fraction.value = Number((event.target as HTMLInputElement).value);
            place();
          },
        })
      : null,
    on
      ? h("div", { class: "je-segments" }, [
          segment("flip", flipped.value, "Keep the other side of the cut", () => {
            flipped.value = !flipped.value;
            place();
          }),
        ])
      : null,
  ]);
});

export const section = definePlugin({
  name: "section",
  panels: { section: { component: SectionBar, side: "top" } },
  setup: installSection,
});
