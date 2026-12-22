/**
 * The timeline and the Fixtures, around the view (ADR-0019, ADR-0020).
 *
 * Nothing about the joint is decided or kept here: the bridge sends a state,
 * the panels draw it, and what is done in them goes back as an action.
 */
import "./panels.css";
import "./style.css";

import { definePlugin } from "@compas-dev/compas-threejs-ts";

import { useDimensions } from "./dimensions";
import Panels from "./Panels.vue";
import { usePickingViewer } from "./picking";
import { designer, receive, send, type BridgeState } from "./state";

export const timeline = definePlugin({
  name: "timeline",
  panels: { timeline: { component: Panels, side: "top" } },
  setup(viewer) {
    const listen = ({ data }: MessageEvent<{ type?: string; state?: BridgeState; expertMode?: boolean }>): void => {
      if (data?.type === "timeline") {
        designer.expertMode = data.expertMode ?? false;
        receive(data.state ?? null);
      }
      // Another bridge, or none: what was shown is not its.
      else if (data?.type === "reset") receive(null);
    };
    window.addEventListener("message", listen);
    // The beam clicked is the one the next step is for. It stays so when the selection goes, as it
    // does with every Run: the timeline has the button that lets go of it.
    const stopSelection = viewer.selection.onChange((guid) => {
      if (guid && designer.state) void send("beam", { guid });
    });
    const stops = [usePickingViewer(viewer), useDimensions(viewer), stopSelection, () => window.removeEventListener("message", listen)];
    // A viewport opened after the Run missed its state.
    void send("ready");
    return () => stops.forEach((stop) => stop());
  },
});
