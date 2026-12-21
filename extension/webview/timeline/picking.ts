/** Picking a step field's value in the view: a side of a beam, a plane or a point.
 *
 * While picking, the view's input is the designer's (`beginInteraction`): moving the pointer
 * asks Python what is under it (highlighted in the view, named in the Step panel), a click
 * sets the field to it, Escape or a right click stops. Orbiting still works: a press that
 * drags is not a click. Python says what the objects under the pointer name - this only
 * finds them, nearest first. */
import type { InteractionSession, PluginViewer } from "@compas-dev/compas-threejs-ts";
import * as THREE from "three";

import { atHome } from "../arrange";
import { designer, send, type Picking } from "./state";

let viewer: PluginViewer | null = null;
let session: InteractionSession | null = null;
let stopListening: (() => void) | null = null;
const raycaster = new THREE.Raycaster();
// The view is in metres: lines (a plane's normal) are hit within 3 mm
raycaster.params.Line = { threshold: 0.003 };
raycaster.params.Points = { threshold: 0.003 };

/** Called once, at the plugin's setup. */
export function usePickingViewer(value: PluginViewer): () => void {
  viewer = value;
  return () => {
    stopPicking();
    viewer = null;
  };
}

interface Hit {
  guid: string;
  point: number[];
}

/** The backend objects under the pointer, nearest first, each once. */
function hitsAt(event: { clientX: number; clientY: number }): Hit[] {
  if (!viewer) return [];
  const ray = viewer.three.pointerRay(event);
  if (!ray) return [];
  raycaster.ray.copy(ray);
  const objects = viewer.three.objects();
  const owner = new Map<THREE.Object3D, string>();
  for (const { guid, object } of objects) object.traverse((child) => owner.set(child, guid));
  const found = raycaster.intersectObjects(
    objects.map(({ object }) => object),
    true,
  );
  const result: Hit[] = [];
  const seen = new Set<string>();
  for (const hit of found) {
    const guid = owner.get(hit.object);
    if (!guid || seen.has(guid) || !isShown(hit.object)) continue;
    seen.add(guid);
    // A beam moved aside is picked where the joint has it.
    result.push({ guid, point: atHome(hit.object, hit.point).toArray() });
    if (result.length >= 6) break;
  }
  return result;
}

function isShown(object: THREE.Object3D): boolean {
  for (let current: THREE.Object3D | null = object; current; current = current.parent) {
    if (!current.visible) return false;
  }
  return true;
}

/** Starts picking a field's value in the view (stopping one being picked). */
export function startPicking(field: Omit<Picking, "label">): void {
  stopPicking();
  if (!viewer) return;
  const current = viewer;
  designer.picking = { ...field, label: "" };
  let pending = 0;
  let last: MouseEvent | null = null;
  let down: { x: number; y: number } | null = null;
  let shift = false;

  const message = (hits: Hit[]) => ({ stepId: field.stepId, field: field.field, type: field.type, beam: field.beam, shift, hits });
  // One question at a time: the pointer moves faster than the joint runs, so a move made
  // while one is out is asked about once it is answered.
  let asking = false;
  let again = false;
  const ask = async () => {
    pending = 0;
    if (!last || !designer.picking) return;
    asking = true;
    const answer = await send("pick_hover", message(hitsAt(last)));
    asking = false;
    if (designer.picking) designer.picking.label = answer?.pick?.label ?? "";
    if (again) {
      again = false;
      hoverSoon();
    }
  };
  const hoverSoon = () => {
    if (asking) again = true;
    else if (!pending) pending = window.requestAnimationFrame(() => void ask());
  };

  session = current.three.beginInteraction({
    onPointerDown(event) {
      if (event.button === 2) return stopPicking();
      if (event.button === 0) down = { x: event.clientX, y: event.clientY };
    },
    onPointerMove(event) {
      last = event;
      shift = event.shiftKey;
      hoverSoon();
    },
    onKeyDown(event) {
      if (event.key === "Escape") stopPicking();
      if (event.key === "Shift" && last) {
        shift = true;
        hoverSoon();
      }
    },
    onInterrupt() {
      cleanUp();
    },
  });

  // A click: a press and release without dragging (a drag orbits the view)
  const onUp = (event: PointerEvent) => {
    if (event.button !== 0 || !down) return;
    const moved = Math.hypot(event.clientX - down.x, event.clientY - down.y);
    down = null;
    if (moved > 4 || event.target !== current.three.canvas) return;
    shift = event.shiftKey;
    send("pick", message(hitsAt(event)));
    stopPicking();
  };
  const onKeyUp = (event: KeyboardEvent) => {
    if (event.key === "Shift") shift = false;
  };
  window.addEventListener("pointerup", onUp);
  window.addEventListener("keyup", onKeyUp);
  const canvas = current.three.canvas;
  const cursor = canvas.style.cursor;
  canvas.style.cursor = "crosshair";
  stopListening = () => {
    window.removeEventListener("pointerup", onUp);
    window.removeEventListener("keyup", onKeyUp);
    window.cancelAnimationFrame(pending);
    canvas.style.cursor = cursor;
  };
}

function cleanUp(): void {
  stopListening?.();
  stopListening = null;
  session = null;
  if (designer.picking) {
    designer.picking = null;
    send("hover", { ref: null });
  }
}

/** Stops picking, if picking. */
export function stopPicking(): void {
  const active = session;
  session = null;
  active?.release();
  cleanUp();
}

/** Whether `field` of step `stepId` is being picked. */
export function isPicking(stepId: string, field: string): boolean {
  return designer.picking?.stepId === stepId && designer.picking.field === field;
}
