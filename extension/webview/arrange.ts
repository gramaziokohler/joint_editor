/**
 * Moving beams out of the way, and putting them back.
 *
 * Click a beam and drag its gizmo to see past it. A drag is a way of looking,
 * like the camera: nothing goes to Python, and the joint doesn't change. While
 * any beam is off its place a button says so and puts them all back. A Run
 * redraws every beam where the joint has it, so it puts them back too. A beam
 * carries its ref sides - patches, axes and labels - along with it.
 */
import type { PluginViewer } from "@compas-dev/compas-threejs-ts";
import { definePlugin } from "@compas-dev/compas-threejs-ts";
import type * as THREE from "three";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import { Teleport, defineComponent, h, ref } from "vue";

/** Every moved beam, with the placement it arrived with. */
const home = new Map<THREE.Object3D, THREE.Matrix4>();
/** Everything carried along with a moved beam, with the placement it arrived with. */
const followerHome = new Map<THREE.Object3D, THREE.Matrix4>();
const movedCount = ref(0);
/** The last two groups of every beam mesh's guid (`BEAM_GUID_TAIL` in viewport.py). */
const BEAM_GUID_TAIL = "bea3-000000000000";

/** Where `point` of `object`, or of something inside it, is with every moved beam put back. */
export function atHome(object: THREE.Object3D, point: THREE.Vector3): THREE.Vector3 {
  for (let moved: THREE.Object3D | null = object; moved; moved = moved.parent) {
    const start = home.get(moved) ?? followerHome.get(moved);
    if (start) return point.clone().applyMatrix4(moved.matrix.clone().invert()).applyMatrix4(start);
  }
  return point.clone();
}

function place(object: THREE.Object3D, matrix: THREE.Matrix4): void {
  matrix.decompose(object.position, object.quaternion, object.scale);
  object.updateMatrix();
}

function forget(object: THREE.Object3D): void {
  home.delete(object);
  movedCount.value = home.size;
}

function resetPlacements(): void {
  for (const [object, matrix] of [...home, ...followerHome]) place(object, matrix);
  home.clear();
  followerHome.clear();
  movedCount.value = 0;
}

/** A beam a Run replaced has left the scene; its replacement arrived in place. */
function forgetReplaced(): void {
  for (const object of home.keys()) if (!object.parent) forget(object);
  for (const object of followerHome.keys()) if (!object.parent) followerHome.delete(object);
}

function installGizmo(viewer: PluginViewer): () => void {
  const { three } = viewer;
  const controls = new TransformControls(three.camera, three.canvas);
  const removeHelper = three.addOverlay(controls.getHelper());
  let selected: string | null = null;
  let releaseDrag: (() => void)[] = [];
  let followers: THREE.Object3D[] = [];

  // What the viewport drew for a beam has a guid starting with the beam's own first three
  // groups (`_owned_guid` in viewport.py): the guid is all compas_threejs passes to the browser.
  const followersOf = (guid: string): THREE.Object3D[] =>
    three
      .objects()
      .filter((other) => other.guid !== guid && other.guid.slice(0, 19) === guid.slice(0, 19))
      .map((other) => other.object);

  controls.addEventListener("dragging-changed", ({ value: dragging }) => {
    const object = controls.object;
    if (!object) return;
    object.updateMatrix();
    if (dragging) {
      if (!home.has(object)) home.set(object, object.matrix.clone());
      followers = selected ? followersOf(selected) : [];
      for (const follower of followers) {
        follower.updateMatrix();
        if (!followerHome.has(follower)) followerHome.set(follower, follower.matrix.clone());
      }
      releaseDrag = [three.pauseNavigation(), ...(selected ? [three.holdObjectUpdates(selected)] : [])];
      return;
    }
    releaseDrag.forEach((release) => release());
    releaseDrag = [];
    if (object.matrix.equals(home.get(object)!)) forget(object);
    else movedCount.value = home.size;
  });

  controls.addEventListener("objectChange", () => {
    const object = controls.object;
    const start = object && home.get(object);
    if (!start) return;
    object.updateMatrix();
    const moved = object.matrix.clone().multiply(start.clone().invert());
    for (const follower of followers) place(follower, moved.clone().multiply(followerHome.get(follower)!));
  });

  const stopSelection = viewer.selection.onChange((guid) => {
    selected = guid;
    const object = guid ? three.object(guid) : undefined;
    if (object) controls.attach(object);
    else controls.detach();
  });
  // Only beams and opaque meshes are moved: lines are picked from a whole scene unit away, so a
  // ref-side frame would take the click meant for the beam it sits on, and a see-through ref-side
  // patch lying on a beam is clicked through to it. A beam is picked whatever it looks like:
  // see-through in wireframe, ghosted, or Stale.
  const unpickable = new WeakSet<THREE.Object3D>();
  const isOpaqueMesh = (object: THREE.Object3D): boolean => {
    const mesh = object as THREE.Mesh;
    return mesh.isMesh === true && ![mesh.material].flat().some((material) => material.transparent);
  };
  const onlyBeamsAndOpaqueMeshesPickable = (): void => {
    for (const { guid, object } of three.objects()) {
      if (guid.endsWith(BEAM_GUID_TAIL) || isOpaqueMesh(object) || unpickable.has(object)) continue;
      viewer.objects.setPickable(guid, false);
      unpickable.add(object);
    }
  };
  // A click on a gizmo handle must not pick, or deselect, anything.
  const removeGuard = three.addPickGuard(() => {
    onlyBeamsAndOpaqueMeshesPickable();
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

// Bottom centre of the viewer, over the canvas (overlay.css), so it is near the beams it puts back.
const ResetButton = defineComponent(() => () => {
  const count = movedCount.value;
  if (count === 0) return null;
  return h(Teleport, { to: "body" }, [
    h(
      "button",
      { type: "button", class: "je-button je-reset-placements", title: "Put every moved beam back where the joint has it.", onClick: resetPlacements },
      `↺ reset ${count === 1 ? "1 moved beam" : `${count} moved beams`}`,
    ),
  ]);
});

export const arrange = definePlugin({
  name: "arrange",
  panels: { reset: { component: ResetButton, side: "top" } },
  setup: installGizmo,
});
