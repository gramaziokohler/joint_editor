/**
 * The renderer half of the panel mechanism: draws whatever
 * `joint_editor.panel` says exists, over the `compas_threejs` viewer.
 *
 * It knows about element *types* and nothing else. What elements there are,
 * what they are called, when they change and what an interaction does are
 * all Python's (`joint_editor.ui`), so adding a control to the viewport is
 * an edit there and not here. Adding a new *kind* of control is one entry in
 * `RENDERERS` plus a class in `panel.py`.
 *
 * It reads its own endpoints rather than listening on the viewer's
 * websocket, because that socket speaks `compas_threejs`'s protocol and is
 * not ours to add messages to.
 */

const STATE_URL = "/joint-editor/panel";
const EVENT_URL = "/joint-editor/panel/event";
const POLL_MS = 500;

// A drag posts on every `input` event; at 60 Hz that is a request every
// 16 ms for as long as a Sweep lasts. Trailing-edge throttled so Python sees
// a steady stream and, crucially, always sees where the drag ended.
const POST_MS = 60;

// `?je_stock_ui=1` leaves the viewer exactly as it ships - no hiding, no
// overlay. The escape hatch matters because everything overlay.css hides is
// selected out of a minified bundle: when a control goes missing after a
// dependency upgrade, this is how you tell which side broke it.
const stockUi = new URLSearchParams(window.location.search).get("je_stock_ui") === "1";

// In the extension's webview there is no HTTP server to ask: the page sets
// this, and relays the same two requests to the bridge over its stdio
// (ADR-0017). In a browser, it is the viewer's own port.
const host = window.jointEditorHost;

async function fetchState(url, init) {
  const response = await fetch(url, init);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

const getState = () => (host ? host.request("panel", {}) : fetchState(STATE_URL, { cache: "no-store" }));

const sendEvent = (id, value) =>
  host
    ? host.request("panel_event", { element: id, value })
    : fetchState(EVENT_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, value }),
      });

function element(tag, className, parent) {
  const node = document.createElement(tag);
  node.className = className;
  if (parent) parent.appendChild(node);
  return node;
}

/**
 * One entry per `Element.TYPE` in `panel.py`. Each builds its DOM into
 * `root` once and returns the function that applies a new state to it - so a
 * re-render updates controls in place rather than replacing them, which is
 * what keeps focus, caret and an in-progress drag alive across polls.
 */
const RENDERERS = {
  readout(root, spec, post) {
    element("span", "je-dot", root);
    const label = element("span", "je-label", root);
    const value = element("span", "je-value", root);
    return (s) => {
      root.dataset.tone = s.tone;
      label.textContent = s.label;
      value.textContent = s.value;
    };
  },

  toggle(root, spec, post) {
    const input = element("input", "je-checkbox", root);
    input.type = "checkbox";
    input.id = `je-el-${spec.id}`;
    const label = element("label", "je-label", root);
    label.htmlFor = input.id;
    input.addEventListener("change", () => post(spec.id, input.checked));
    return (s) => {
      input.checked = s.value;
      label.textContent = s.label;
    };
  },

  button(root, spec, post) {
    const button = element("button", "je-button", root);
    button.type = "button";
    button.addEventListener("click", () => post(spec.id, null));
    return (s) => {
      button.textContent = s.label;
    };
  },

  choice(root, spec, post) {
    const label = element("span", "je-label", root);
    const group = element("div", "je-segments", root);
    const buttons = new Map(); // option -> button
    return (s) => {
      label.textContent = s.label;
      // Options are fixed for an element's lifetime in practice, but built
      // lazily so a changed list still renders rather than going missing.
      for (const option of s.options) {
        if (buttons.has(option)) continue;
        const button = element("button", "je-segment", group);
        button.type = "button";
        button.textContent = option;
        button.addEventListener("click", () => post(spec.id, option));
        buttons.set(option, button);
      }
      for (const [option, button] of buttons) {
        button.hidden = !s.options.includes(option);
        button.setAttribute("aria-pressed", String(option === s.value));
      }
    };
  },

  slider(root, spec, post) {
    const label = element("span", "je-label", root);
    const input = element("input", "je-range", root);
    input.type = "range";
    const value = element("span", "je-value", root);
    input.addEventListener("input", () => {
      // Shown from the control rather than waiting for the round trip: a
      // number that lags the thumb it belongs to reads as a stuck UI.
      value.textContent = input.value;
      post(spec.id, Number(input.value));
    });
    return (s) => {
      label.textContent = s.label;
      input.min = s.min;
      input.max = s.max;
      input.step = s.step;
      input.value = s.value;
      value.textContent = s.value;
    };
  },
};

function unknownRenderer(root, spec) {
  // Loud rather than absent: an element Python declared and the page cannot
  // draw means these two have drifted, and a silently missing control is the
  // hardest version of that to notice.
  const label = element("span", "je-label", root);
  const value = element("span", "je-value", root);
  return (s) => {
    root.dataset.tone = "bad";
    label.textContent = s.label;
    value.textContent = `no renderer for "${s.type}"`;
  };
}

function throttle(fn, ms) {
  let last = 0;
  let pending = null;
  let timer = null;
  const fire = () => {
    last = Date.now();
    timer = null;
    const args = pending;
    pending = null;
    fn(...args);
  };
  return (...args) => {
    pending = args;
    if (timer) return;
    const wait = Math.max(0, ms - (Date.now() - last));
    timer = setTimeout(fire, wait);
  };
}

function start() {
  if (stockUi) {
    return;
  }
  document.documentElement.classList.add("je-chrome-hidden");

  const overlay = element("div", "je-overlay", document.body);
  const boxes = element("div", "je-boxes", overlay);
  const offline = element("div", "je-notice", overlay);
  offline.textContent = "bridge offline";

  // One box per group, side by side, the main one first. A group other than
  // the main one is titled with its name.
  const groups = new Map(); // group name -> { box, body }
  const groupFor = (name = "main") => {
    let group = groups.get(name);
    if (group) return group;
    const box = element("div", "je-panel", boxes);
    box.dataset.group = name;
    if (name !== "main") element("div", "je-group-title", box).textContent = name;
    const body = element("div", "je-group-body", box);
    group = { box, body };
    groups.set(name, group);
    return group;
  };
  groupFor("main");

  const nodes = new Map(); // element id -> { type, root, apply }
  let version = null;
  // The one element the developer currently has hold of. Nothing overwrites
  // it until they let go, so a poll landing mid-drag cannot snap the thumb
  // back to where the last round trip left it.
  let held = null;

  const release = () => {
    if (held === null) return;
    held = null;
    // Whatever arrived while it was held was skipped, so the next poll has
    // to re-render even if the version has not moved since.
    version = null;
  };
  boxes.addEventListener("pointerdown", (event) => {
    const node = event.target.closest("[data-element-id]");
    held = node ? node.dataset.elementId : null;
  });
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);

  const apply = (state) => {
    overlay.dataset.connection = "online";
    // An overlay with nothing in it should not be a floating empty box.
    overlay.hidden = state.elements.length === 0;
    if (state.version === version) return;
    version = state.version;

    const present = new Set();
    const previous = new Map(); // group name -> the node placed last in it
    for (const spec of state.elements) {
      present.add(spec.id);
      let node = nodes.get(spec.id);
      if (!node || node.type !== spec.type) {
        if (node) node.root.remove();
        node = create(spec);
        nodes.set(spec.id, node);
      }
      // Python's declaration order is the order within a group, including
      // when an element is added between two that already exist.
      const name = spec.group || "main";
      const { body } = groupFor(name);
      const last = previous.get(name);
      const slot = last ? last.root.nextSibling : body.firstChild;
      if (slot !== node.root) body.insertBefore(node.root, slot);
      if (spec.id !== held) node.apply(spec);
      previous.set(name, node);
    }
    for (const [id, node] of nodes) {
      if (present.has(id)) continue;
      node.root.remove();
      nodes.delete(id);
    }
    for (const { box, body } of groups.values()) box.hidden = !body.firstChild;
  };

  const post = throttle(async (id, value) => {
    try {
      // The handler's answer is the authoritative state - a clamped slider
      // or a readout the handler updated arrives here rather than a poll
      // later.
      apply(await sendEvent(id, value));
    } catch (error) {
      goOffline();
    }
  }, POST_MS);

  const create = (spec) => {
    const root = element("div", `je-element je-${spec.type}`);
    root.dataset.elementId = spec.id;
    const renderer = RENDERERS[spec.type] || unknownRenderer;
    return { type: spec.type, root, apply: renderer(root, spec, post) };
  };

  const goOffline = () => {
    // The bridge going away is the ordinary case here - the extension
    // restarts it whenever the interpreter selection changes - so this is a
    // state to render, not an error to report. The elements stay on screen,
    // dimmed: what they last said is still what the viewport last drew.
    overlay.dataset.connection = "offline";
    overlay.hidden = false;
  };

  const poll = async () => {
    try {
      apply(await getState());
    } catch (error) {
      goOffline();
    }
  };

  poll();
  setInterval(poll, POLL_MS);
}

// The viewer mounts into #app on its own schedule; the overlay is appended
// to <body> and positioned fixed, so it does not need to wait for that.
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", start);
} else {
  start();
}
