/** The measured distances, drawn in the view as dimensions: a line with arrowheads between
 * the two things measured, seen through the beams, and its value as a label that follows
 * the camera. Python sends them (`state.dimensions`). */
import type { PluginViewer } from "@compas-dev/compas-threejs-ts";
import * as THREE from "three";
import { watch } from "vue";

import { designer, send, type Dimension } from "./state";

const COLOR = "#7e57c2";
const SELECTED = "#eb6834";

export function useDimensions(viewer: PluginViewer): () => void {
  const group = new THREE.Group();
  group.renderOrder = 10;
  const removeOverlay = viewer.three.addOverlay(group);
  const labels = document.createElement("div");
  labels.className = "jd-dimension-labels";
  document.body.appendChild(labels);
  let shown: { dimension: Dimension; middle: THREE.Vector3; label: HTMLElement }[] = [];

  function clear() {
    for (const child of [...group.children]) {
      group.remove(child);
      child.traverse((object) => {
        const mesh = object as THREE.Mesh;
        mesh.geometry?.dispose();
        const material = mesh.material as THREE.Material | THREE.Material[] | undefined;
        (Array.isArray(material) ? material : material ? [material] : []).forEach((m) => m.dispose());
      });
    }
    labels.replaceChildren();
    shown = [];
  }

  function draw(dimensions: Dimension[]) {
    clear();
    for (const dimension of dimensions) {
      const a = new THREE.Vector3(...dimension.a);
      const b = new THREE.Vector3(...dimension.b);
      const length = a.distanceTo(b);
      if (length < 1e-6) continue;
      const color = dimension.selected ? SELECTED : COLOR;
      const middle = a.clone().add(b).multiplyScalar(0.5);
      const head = Math.min(0.012, length * 0.3);
      for (const [from, to] of [
        [middle, a],
        [middle, b],
      ]) {
        const direction = to.clone().sub(from);
        const arrow = new THREE.ArrowHelper(direction.clone().normalize(), from, direction.length(), color, head, head * 0.5);
        arrow.traverse((object) => {
          const material = (object as THREE.Mesh).material as THREE.Material | undefined;
          if (material) {
            material.depthTest = false;
            material.transparent = true;
          }
          object.renderOrder = 10;
        });
        group.add(arrow);
      }
      const label = document.createElement("button");
      label.type = "button";
      label.className = "jd-dimension-label";
      if (dimension.selected) label.classList.add("jd-dimension-selected");
      label.textContent = dimension.text;
      label.title = "Select the step that measures it";
      label.addEventListener("click", () => send("select", { id: dimension.id }));
      labels.appendChild(label);
      shown.push({ dimension, middle, label });
    }
    place();
  }

  // Labels follow the camera, every frame
  const projected = new THREE.Vector3();
  let frame = 0;
  function place() {
    const rect = viewer.three.canvas.getBoundingClientRect();
    for (const { middle, label } of shown) {
      projected.copy(middle).project(viewer.three.camera);
      const visible = projected.z < 1 && Math.abs(projected.x) <= 1.05 && Math.abs(projected.y) <= 1.05;
      label.style.display = visible ? "" : "none";
      if (!visible) continue;
      const x = rect.left + ((projected.x + 1) / 2) * rect.width;
      const y = rect.top + ((1 - projected.y) / 2) * rect.height;
      label.style.transform = `translate(${x}px, ${y}px) translate(-50%, -130%)`;
    }
  }
  function loop() {
    if (shown.length) place();
    frame = window.requestAnimationFrame(loop);
  }
  frame = window.requestAnimationFrame(loop);

  const stop = watch(
    () => designer.state?.dimensions,
    (dimensions) => draw(dimensions ?? []),
    { immediate: true },
  );

  return () => {
    stop();
    window.cancelAnimationFrame(frame);
    clear();
    removeOverlay();
    labels.remove();
  };
}
