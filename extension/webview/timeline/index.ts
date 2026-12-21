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
import { receive, send, type BridgeState } from "./state";

export const timeline = definePlugin({
  name: "timeline",
  panels: { timeline: { component: Panels, side: "top" } },
  setup(viewer) {
    const listen = ({ data }: MessageEvent<{ type?: string; state?: BridgeState }>): void => {
      if (data?.type === "timeline") receive(data.state ?? null);
      // Another bridge, or none: what was shown is not its.
      else if (data?.type === "reset") receive(null);
    };
    window.addEventListener("message", listen);
    const stops = [usePickingViewer(viewer), useDimensions(viewer), () => window.removeEventListener("message", listen)];
    // A viewport opened after the Run missed its state.
    void send("ready");
    return () => stops.forEach((stop) => stop());
  },
});
