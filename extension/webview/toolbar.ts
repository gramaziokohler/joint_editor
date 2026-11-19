/**
 * Where the viewer's plugins draw their controls: the overlay's toolbar, so one bar holds every way
 * of looking, styled by the overlay's one stylesheet.
 *
 * The overlay and the viewer start on their own schedules, so the mount point may not exist yet
 * when a plugin first renders; it is watched for. With `?je_stock_ui=1` there is no overlay, and a
 * plugin's controls are drawn where they always were, in the viewer's own top panel.
 */
import type { VNode } from "vue";
import { Teleport, defineComponent, h, ref } from "vue";

const MOUNT = ".je-toolbar-plugins";
const stockUi = new URLSearchParams(window.location.search).get("je_stock_ui") === "1";
const mount = ref<HTMLElement | null>(null);

function watchForMount(): void {
  const found = (): boolean => {
    mount.value = document.querySelector<HTMLElement>(MOUNT);
    return mount.value !== null;
  };
  if (stockUi || found()) return;
  const observer = new MutationObserver(() => found() && observer.disconnect());
  observer.observe(document.body, { childList: true, subtree: true });
}
watchForMount();

/** A plugin panel whose content is drawn in the toolbar, or in place under `?je_stock_ui=1`. */
export function inToolbar(content: () => VNode | null) {
  return defineComponent(() => () => {
    const node = content();
    if (node === null) return null;
    if (mount.value) return h(Teleport, { to: mount.value }, [node]);
    return stockUi ? h("div", { style: "pointer-events: auto" }, [node]) : null;
  });
}
