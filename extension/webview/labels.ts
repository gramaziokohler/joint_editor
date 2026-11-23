/**
 * Labels that land on each other are shown as one tag saying how many ("2 labels"). With the
 * pointer over it they spread out in a column, each readable; moving off stacks them again.
 *
 * Labels are the viewer's CSS2D tags (`.text-tag`), which it places every frame with `transform`.
 * This only reads where they ended up, and moves them with the `translate` property, which the
 * viewer's `transform` leaves alone. A way of looking: nothing goes to Python.
 */
import type { PluginViewer } from "@compas-dev/compas-threejs-ts";
import { definePlugin } from "@compas-dev/compas-threejs-ts";

const COUNT = "je-label-count";
const TAGS = `.text-tag:not(.${COUNT})`;
const HIDDEN = "je-label-hidden";
const SPREAD = "je-label-spread";
/** px between spread labels, and around a group or its column the pointer may stray into. */
const GAP = 2;
const MARGIN = 6;

type Box = { left: number; top: number; right: number; bottom: number };

const overlaps = (a: Box, b: Box): boolean => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
const around = (boxes: Box[], margin = 0): Box => ({
  left: Math.min(...boxes.map((b) => b.left)) - margin,
  top: Math.min(...boxes.map((b) => b.top)) - margin,
  right: Math.max(...boxes.map((b) => b.right)) + margin,
  bottom: Math.max(...boxes.map((b) => b.bottom)) + margin,
});
const contains = (b: Box, x: number, y: number): boolean => b.left <= x && x <= b.right && b.top <= y && y <= b.bottom;

/** The indices of boxes that overlap, directly or through others, in groups of two or more. */
export function overlapping(boxes: Box[]): number[][] {
  const parent = boxes.map((_, i) => i);
  const root = (i: number): number => (parent[i] === i ? i : (parent[i] = root(parent[i])));
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) if (overlaps(boxes[i], boxes[j])) parent[root(i)] = root(j);
  }
  const groups = new Map<number, number[]>();
  boxes.forEach((_, i) => groups.set(root(i), [...(groups.get(root(i)) ?? []), i]));
  return [...groups.values()].filter((group) => group.length > 1);
}

function install(viewer: PluginViewer): () => void {
  const counts: HTMLDivElement[] = [];
  let pointer = { x: NaN, y: NaN, pressed: false };
  /** The group the pointer opened, in its column's order, until the pointer leaves. */
  let spread: HTMLElement[] = [];

  const onMove = (event: PointerEvent): void => {
    pointer = { x: event.clientX, y: event.clientY, pressed: event.buttons !== 0 };
  };
  const onLeave = (): void => {
    pointer = { x: NaN, y: NaN, pressed: false };
  };
  window.addEventListener("pointermove", onMove);
  document.documentElement.addEventListener("pointerleave", onLeave);

  const tick = (): void => {
    frame = requestAnimationFrame(tick);
    const tags = [...viewer.root.querySelectorAll<HTMLElement>(TAGS)].filter((tag) => tag.style.display !== "none");
    // Where the viewer put them, from its `transform` alone: the box on screen also carries the
    // `translate` this slides them with, and read back mid-slide it jitters.
    const boxes = tags.map((tag) => {
      const parent = (tag.offsetParent ?? document.body).getBoundingClientRect();
      const { e, f } = new DOMMatrixReadOnly(getComputedStyle(tag).transform);
      return new DOMRect(parent.left + tag.offsetLeft + e, parent.top + tag.offsetTop + f, tag.offsetWidth, tag.offsetHeight);
    });
    const groups = overlapping(boxes);
    const layer = tags[0]?.parentElement?.getBoundingClientRect();

    const grouped = new Set(groups.flat());
    tags.forEach((tag, i) => {
      if (grouped.has(i)) return;
      tag.style.translate = "";
      tag.classList.remove(HIDDEN, SPREAD);
    });

    let stillSpread = false;
    groups.forEach((group, n) => {
      const members = group.map((i) => tags[i]);
      const area = around(group.map((i) => boxes[i]));
      const cx = (area.left + area.right) / 2;
      const cy = (area.top + area.bottom) / 2;
      const open = members.some((tag) => spread.includes(tag)) || (!pointer.pressed && contains(around([area], MARGIN), pointer.x, pointer.y));

      let column: Box | undefined;
      let order: number[] = [];
      if (open) {
        // Ordered as it opens, then kept: labels on one anchor tie, and re-sorting them by where
        // they measure mid-slide swaps them every frame.
        const rank = (i: number): number => (spread.includes(tags[i]) ? spread.indexOf(tags[i]) : Infinity);
        order = [...group].sort((a, b) => rank(a) - rank(b) || boxes[a].top - boxes[b].top || boxes[a].left - boxes[b].left);
        const height = order.reduce((sum, i) => sum + boxes[i].height, GAP * (order.length - 1));
        let y = cy - height / 2;
        for (const i of order) {
          const box = boxes[i];
          tags[i].style.translate = `${cx - (box.left + box.width / 2)}px ${y - box.top}px`;
          y += box.height + GAP;
        }
        const width = Math.max(...order.map((i) => boxes[i].width));
        column = { left: cx - width / 2, top: cy - height / 2, right: cx + width / 2, bottom: cy + height / 2 };
      }
      if (column && contains(around([area, column], MARGIN), pointer.x, pointer.y)) {
        spread = order.map((i) => tags[i]);
        stillSpread = true;
      } else {
        members.forEach((tag) => (tag.style.translate = ""));
        column = undefined;
      }
      members.forEach((tag) => {
        tag.classList.toggle(HIDDEN, !column);
        tag.classList.toggle(SPREAD, !!column);
      });

      const count = (counts[n] ??= Object.assign(document.createElement("div"), { className: `text-tag ${COUNT}` }));
      if (layer && count.parentElement !== tags[0].parentElement) tags[0].parentElement!.append(count);
      count.hidden = false;
      count.classList.toggle(SPREAD, !!column);
      count.textContent = `${group.length} labels`;
      if (layer) {
        count.style.left = `${cx - layer.left}px`;
        count.style.top = `${cy - layer.top}px`;
      }
    });
    if (!stillSpread) spread = [];
    counts.slice(groups.length).forEach((count) => (count.hidden = true));
  };
  let frame = requestAnimationFrame(tick);

  return () => {
    cancelAnimationFrame(frame);
    window.removeEventListener("pointermove", onMove);
    document.documentElement.removeEventListener("pointerleave", onLeave);
    counts.forEach((count) => count.remove());
    viewer.root.querySelectorAll<HTMLElement>(TAGS).forEach((tag) => {
      tag.style.translate = "";
      tag.classList.remove(HIDDEN, SPREAD);
    });
  };
}

export const labels = definePlugin({ name: "labels", setup: install });
