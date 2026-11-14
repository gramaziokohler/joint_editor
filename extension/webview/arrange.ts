/**
 * Moving beams out of the way, and putting them back.
 *
 * Click a beam and drag its gizmo to see past it. A drag is a way of looking,
 * like the camera: nothing goes to Python, and the joint doesn't change. While
 * any beam is off its place a button says so and puts them all back. A Run
 * redraws every beam where the joint has it, so it puts them back too.
 */
import type { PluginViewer } from "@compas-dev/compas-threejs-ts";
import { Button, definePlugin } from "@compas-dev/compas-threejs-ts";
import type * as THREE from "three";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import { defineComponent, h, ref } from "vue";

/** Every moved beam, with the placement it arrived with. */
const home = new Map<THREE.Object3D, THREE.Matrix4>();
const movedCount = ref(0);

function forget(object: THREE.Object3D): void {
  home.delete(object);
  movedCount.value = home.size;
}

function resetPlacements(): void {
  for (const [object, matrix] of home) {
    matrix.decompose(object.position, object.quaternion, object.scale);
    object.updateMatrix();
  }
  home.clear();
  movedCount.value = 0;
}

/** A beam a Run replaced has left the scene; its replacement arrived in place. */
function forgetReplaced(): void {
  for (const object of home.keys()) if (!object.parent) forget(object);
}

function installGizmo(viewer: PluginViewer): () => void {
  const { three } = viewer;
  const controls = new TransformControls(three.camera, three.canvas);
  const removeHelper = three.addOverlay(controls.getHelper());
  let selected: string | null = null;
  let releaseDrag: (() => void)[] = [];

  controls.addEventListener("dragging-changed", ({ value: dragging }) => {
    const object = controls.object;
    if (!object) return;
    object.updateMatrix();
    if (dragging) {
      if (!home.has(object)) home.set(object, object.matrix.clone());
      releaseDrag = [three.pauseNavigation(), ...(selected ? [three.holdObjectUpdates(selected)] : [])];
      return;
    }
    releaseDrag.forEach((release) => release());
    releaseDrag = [];
    if (object.matrix.equals(home.get(object)!)) forget(object);
    else movedCount.value = home.size;
  });

  const stopSelection = viewer.selection.onChange((guid) => {
    selected = guid;
    const object = guid ? three.object(guid) : undefined;
    if (object) controls.attach(object);
    else controls.detach();
  });
  // Only meshes are moved: lines are picked from a whole scene unit away, so a ref-side frame
  // would take the click meant for the beam it sits on.
  const unpickable = new WeakSet<THREE.Object3D>();
  const onlyMeshesPickable = (): void => {
    for (const { guid, object } of three.objects()) {
      if ((object as THREE.Mesh).isMesh || unpickable.has(object)) continue;
      viewer.objects.setPickable(guid, false);
      unpickable.add(object);
    }
  };
  // A click on a gizmo handle must not pick, or deselect, anything.
  const removeGuard = three.addPickGuard(() => {
    onlyMeshesPickable();
    return controls.dragging || controls.axis !== null;
  });
  const pruning = window.setInterval(forgetReplaced, 500);

  return () => {
    window.clearInterval(pruning);
    removeGuard();
    stopSelection();
    controls.detach();
    removeHelper();
    controls.dispose();
  };
}

const ResetButton = defineComponent(() => () => {
  const count = movedCount.value;
  if (count === 0) return null;
  return h(
    Button,
    { variant: "secondary", size: "sm", class: "je-reset-placements", title: "Put every moved beam back where the joint has it.", onClick: resetPlacements },
    () => `↺ reset ${count === 1 ? "1 moved beam" : `${count} moved beams`}`,
  );
});

export const arrange = definePlugin({
  name: "arrange",
  panels: { reset: { component: ResetButton, side: "top" } },
  setup: installGizmo,
});
