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

// The icons a Python element may name (`Toggle.icon`, `Readout.icon`). An
// unknown name falls back to the element's label, never to nothing.
const SVG = '<svg aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">';
const ICONS = {
  "beam-roles": `${SVG}<path d="M2 3h7l5 5-5 5H2z"/><circle cx="5.5" cy="8" r="1"/></svg>`,
  "ref-sides": `${SVG}<path d="M3 13V3"/><path d="M3 13h10"/><path d="M3 13l6-6"/></svg>`,
  features: `${SVG}<path d="M2 5h12v6H2z"/><path d="M7 5v3h3V5"/></svg>`,
  package: `${SVG}<path d="M8 1.5l5.5 3v7L8 14.5l-5.5-3v-7z"/><path d="M2.5 4.5L8 7.5l5.5-3"/><path d="M8 7.5v7"/></svg>`,
  file: `${SVG}<path d="M4 1.5h5l3 3v10H4z"/><path d="M9 1.5v3h3"/></svg>`,
};

/** `node` shows icon `name`, or `fallback` as text when there is no such icon. */
function setIcon(node, name, fallback) {
  if (node.dataset.icon === name && node.dataset.fallback === fallback) return;
  node.dataset.icon = name || "";
  node.dataset.fallback = fallback;
  if (ICONS[name]) node.innerHTML = ICONS[name];
  else node.textContent = fallback;
}

/** WebKit cannot colour a range input's filled part, so its track is painted from this. */
function setFill(input) {
  const span = Number(input.max) - Number(input.min);
  const fill = span > 0 ? ((Number(input.value) - Number(input.min)) / span) * 100 : 0;
  input.style.setProperty("--je-fill", `${fill}%`);
}

/**
 * One entry per `Element.TYPE` in `panel.py`. Each builds its DOM into
 * `root` once and returns the function that applies a new state to it - so a
 * re-render updates controls in place rather than replacing them, which is
 * what keeps focus, caret and an in-progress drag alive across polls.
 *
 * `slot` is where the element is drawn (`panel.SLOTS`), for the types that
 * draw differently there.
 */
const RENDERERS = {
  readout(root, spec, post, slot) {
    // In the status bar a readout is its value, with the label as a tooltip -
    // unless the label is itself the name (`mono: "label"`), then both show.
    const mark = element("span", slot === "status" && spec.icon ? "je-icon" : "je-dot", root);
    const label = element("span", "je-label", root);
    const value = element("span", "je-value", root);
    return (s) => {
      root.dataset.tone = s.tone;
      root.title = slot === "status" ? `${s.label}: ${s.value}` : "";
      if (mark.className === "je-icon") setIcon(mark, s.icon, "");
      label.textContent = s.label;
      label.hidden = slot === "status" && s.mono !== "label";
      label.classList.toggle("je-mono", s.mono === "label");
      value.textContent = s.value;
      value.classList.toggle("je-mono", s.mono === "value");
    };
  },

  toggle(root, spec, post, slot) {
    if (slot === "toolbar") {
      const button = element("button", "je-icon-button", root);
      button.type = "button";
      button.addEventListener("click", () => post(spec.id, button.getAttribute("aria-pressed") !== "true"));
      return (s) => {
        button.setAttribute("aria-pressed", String(s.value));
        button.title = s.label;
        button.setAttribute("aria-label", s.label);
        setIcon(button, s.icon, s.label);
      };
    }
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
    group.setAttribute("role", "group");
    const buttons = new Map(); // option -> button
    return (s) => {
      label.textContent = s.label;
      group.setAttribute("aria-label", s.label);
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
    const label = element("label", "je-label", root);
    const input = element("input", "je-range", root);
    input.type = "range";
    input.id = `je-el-${spec.id}`;
    label.htmlFor = input.id;
    const value = element("span", "je-value", root);
    input.addEventListener("input", () => {
      // Shown from the control rather than waiting for the round trip: a
      // number that lags the thumb it belongs to reads as a stuck UI.
      value.textContent = input.value;
      setFill(input);
      post(spec.id, Number(input.value));
    });
    return (s) => {
      label.textContent = s.label;
      input.min = s.min;
      input.max = s.max;
      input.step = s.step;
      input.value = s.value;
      value.textContent = s.value;
      setFill(input);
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

const CHEVRON = (path) => `${SVG}<path d="${path}"/></svg>`;

/**
 * A row inside `bar` that keeps to one line and scrolls sideways, with an
 * arrow at each end shown only while there is more of the row on that side.
 * Returns the row, which is what gets filled.
 */
function scrollingRow(bar) {
  const arrow = (label, path, direction) => {
    const button = element("button", "je-scroll-arrow", bar);
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.innerHTML = CHEVRON(path);
    button.addEventListener("click", () => row.scrollBy({ left: direction * row.clientWidth * 0.6, behavior: "smooth" }));
    return button;
  };
  const back = arrow("Scroll left", "M10 3L5 8l5 5", -1);
  const row = element("div", "je-toolbar-scroll", bar);
  const ahead = arrow("Scroll right", "M6 3l5 5-5 5", 1);

  const update = () => {
    back.hidden = row.scrollLeft <= 0;
    ahead.hidden = row.scrollLeft + row.clientWidth >= row.scrollWidth - 1;
  };
  row.addEventListener("scroll", update, { passive: true });
  new ResizeObserver(update).observe(row);
  // Python's elements and the section plugin's controls come and go.
  new MutationObserver(update).observe(row, { childList: true, subtree: true, attributes: true });
  update();
  return row;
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

  // One container per slot (`panel.SLOTS`). The toolbar's row ends in a mount
  // point for the viewer's section plugin, so one bar holds every way of
  // looking; the row scrolls sideways when the tab is narrower than it.
  const overlay = element("div", "je-overlay", document.body);
  const toolbar = element("div", "je-toolbar", overlay);
  toolbar.setAttribute("role", "toolbar");
  toolbar.setAttribute("aria-label", "Ways of looking");
  const slots = {
    toolbar: scrollingRow(toolbar),
    card: element("div", "je-card", overlay),
    status: element("div", "je-status", overlay),
  };
  slots.status.setAttribute("role", "status");
  const plugins = element("div", "je-toolbar-plugins", slots.toolbar);
  const offline = element("span", "je-offline", slots.status);
  offline.textContent = "bridge offline";

  // One section per group, in its slot, in the order Python declared them.
  // In the card a section is headed by the group's title and detail.
  const groups = new Map(); // group name -> { section, title, detail, body }
  const groupFor = (spec) => {
    let group = groups.get(spec.name);
    if (group) return group;
    const container = slots[spec.slot] || slots.card;
    const section = element("div", "je-group");
    section.dataset.group = spec.name;
    const head = element("div", "je-group-head", section);
    const title = element("span", "je-group-title", head);
    const detail = element("span", "je-group-detail", head);
    const body = element("div", "je-group-body", section);
    container.insertBefore(section, container === slots.toolbar ? plugins : container === slots.status ? offline : null);
    group = { section, head, title, detail, body, slot: spec.slot in slots ? spec.slot : "card" };
    groups.set(spec.name, group);
    return group;
  };

  const nodes = new Map(); // element id -> { type, slot, root, apply }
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
  // On the overlay, so it covers all three containers.
  overlay.addEventListener("pointerdown", (event) => {
    const node = event.target.closest("[data-element-id]");
    held = node ? node.dataset.elementId : null;
  });
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);

  const apply = (state) => {
    overlay.dataset.connection = "online";
    if (state.version === version) return;
    version = state.version;

    for (const spec of state.groups || []) {
      const group = groupFor(spec);
      group.title.textContent = spec.title || "";
      group.detail.textContent = spec.detail || "";
      group.title.hidden = !spec.title;
      group.detail.hidden = !spec.detail;
      group.head.hidden = !spec.title;
    }

    const present = new Set();
    const previous = new Map(); // group name -> the node placed last in it
    for (const spec of state.elements) {
      present.add(spec.id);
      const name = spec.group || "main";
      const group = groupFor({ name, slot: "card" });
      let node = nodes.get(spec.id);
      // A node is drawn for its slot, so moving to another slot rebuilds it.
      if (!node || node.type !== spec.type || node.slot !== group.slot) {
        if (node) node.root.remove();
        node = create(spec, group.slot);
        nodes.set(spec.id, node);
      }
      // Python's declaration order is the order within a group, including
      // when an element is added between two that already exist.
      const last = previous.get(name);
      const place = last ? last.root.nextSibling : group.body.firstChild;
      if (place !== node.root) group.body.insertBefore(node.root, place);
      if (spec.id !== held) node.apply(spec);
      previous.set(name, node);
    }
    for (const [id, node] of nodes) {
      if (present.has(id)) continue;
      node.root.remove();
      nodes.delete(id);
    }
    for (const { section, body } of groups.values()) section.hidden = !body.firstChild;
    slots.card.hidden = ![...slots.card.children].some((section) => !section.hidden);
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

  const create = (spec, slot) => {
    const root = element("div", `je-element je-${spec.type}`);
    root.dataset.elementId = spec.id;
    const renderer = RENDERERS[spec.type] || unknownRenderer;
    return { type: spec.type, slot, root, apply: renderer(root, spec, post, slot) };
  };

  const goOffline = () => {
    // The bridge going away is the ordinary case here - the extension
    // restarts it whenever the interpreter selection changes - so this is a
    // state to render, not an error to report. The elements stay on screen,
    // dimmed: what they last said is still what the viewport last drew.
    overlay.dataset.connection = "offline";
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
