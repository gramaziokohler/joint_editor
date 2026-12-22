<template>
  <Teleport v-if="bridge && bridge.module" to="body">
    <aside v-if="state" class="jd-theme jd-column">
      <div class="jd-box-panel">
        <div class="jd-tabs" role="tablist">
          <button v-for="name in tabs" :key="name" type="button" role="tab" :aria-selected="name === tab && !folded" @click="choose(name)">{{ name }}</button>
          <button type="button" class="jd-fold" :title="folded ? 'Open the panel' : 'Fold the panel'" @click="folded = !folded">
            <ChevronDown v-if="folded" class="size-4" />
            <ChevronUp v-else class="size-4" />
          </button>
        </div>
        <div v-if="!folded" class="jd-scroll">
          <SetupPanel v-if="tab === 'Joint'" />
          <ParametersPanel v-else-if="tab === 'Parameters'" />
          <StepPanel v-else />
        </div>
      </div>
    </aside>
    <aside v-if="state && wide && state.selected" class="jd-theme jd-column jd-column-right">
      <div class="jd-box-panel">
        <div class="jd-scroll"><StepPanel /></div>
      </div>
    </aside>

    <section ref="dock" class="jd-theme jd-dock">
      <div class="jd-dock-head">
        <FixtureStrip v-if="bridge.fixtures.list.length" :fixtures="bridge.fixtures" :trials="bridge.trials" />
        <!-- Off in the settings, still shown out of No-code: it is the way back. -->
        <div v-if="designer.expertMode || (!noCode && bridge.mode !== 'code')" class="jd-modes" role="radiogroup" aria-label="Mode">
          <button type="button" role="radio" class="jd-fixture" :aria-checked="noCode" :disabled="bridge.mode === 'code'" :title="noCodeHelp" @click="toNoCode">No-code</button>
          <button type="button" role="radio" class="jd-fixture" :aria-checked="!noCode" title="Work on the joint's code" @click="toExpert">Expert</button>
        </div>
      </div>
      <div v-if="designer.notice" class="jd-banner jd-banner-bad" role="alert">
        <span>{{ designer.notice }}</span>
        <button class="jd-tool" title="Dismiss" @click="designer.notice = null"><X class="size-4" /></button>
      </div>
      <div v-if="refusal" class="jd-banner" role="alert">
        <Lock class="size-4" />
        <span>{{ refusal }} Going back drops all your changes to the code; Undo in the editor brings them back.</span>
        <button class="jd-button" @click="refusal = null">Keep my code</button>
        <button class="jd-button jd-primary" @click="drop">Drop my changes</button>
      </div>
      <div v-else-if="bridge.mode === 'locked' && !bridge.expert" class="jd-banner">
        <Lock class="size-4" />
        <span>{{ bridge.module }} was edited by hand, so it is in expert mode now.</span>
      </div>
      <div v-else-if="noCode && !state" class="jd-banner">
        <span>The timeline could not be run; see the code's problems.</span>
      </div>
      <TimelinePanel />
    </section>
  </Teleport>
</template>

<script setup lang="ts">
/** All of it, around the view: the joint's panels on the left, the Fixtures and the timeline
 * along the bottom. Over code without a timeline, or in expert mode, only the Fixtures. */
import { ChevronDown, ChevronUp, Lock, X } from "lucide-vue-next";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

import FixtureStrip from "./FixtureStrip.vue";
import ParametersPanel from "./ParametersPanel.vue";
import SetupPanel from "./SetupPanel.vue";
import { designer, send } from "./state";
import StepPanel from "./StepPanel.vue";
import TimelinePanel from "./TimelinePanel.vue";

/** From this width on the step has a column of its own, and the view is still the widest thing. */
const WIDE = 1150;
/** Below this the column would cover the joint, so it starts folded. */
const NARROW = 800;

const bridge = computed(() => designer.bridge);
const state = computed(() => designer.state);

const width = ref(window.innerWidth);
const wide = computed(() => width.value >= WIDE);
const tabs = computed(() => (wide.value ? ["Joint", "Parameters"] : ["Joint", "Parameters", "Step"]));
const tab = ref("Joint");
const folded = ref(window.innerWidth < NARROW);
/** Why the code can't go back to no-code as it is, while that is being asked about. */
const refusal = ref<string | null>(null);

const noCode = computed(() => bridge.value?.mode === "timeline" && !bridge.value.expert);
const noCodeHelp = computed(() =>
  bridge.value?.mode === "code" ? "This joint was written by hand, so it has no steps to edit" : "Build the joint from steps; the code is written for you",
);

/** Opens a tab; the one that is open folds. */
function choose(name: string) {
  folded.value = tab.value === name && !folded.value;
  tab.value = name;
}

async function toNoCode() {
  if (noCode.value) return;
  const answer = await send("back_to_timeline");
  refusal.value = answer?.notice ?? null;
  if (answer) designer.notice = null;
}

function toExpert() {
  refusal.value = null;
  void send("expert");
}

function drop() {
  refusal.value = null;
  void send("back_to_timeline", { drop: true });
}

// Selecting a step is asking to see it.
watch(
  () => state.value?.selected,
  (selected) => {
    if (!selected || wide.value) return;
    tab.value = "Step";
    folded.value = false;
  },
);
watch(wide, (now) => {
  if (now && tab.value === "Step") tab.value = "Joint";
});
watch(
  [() => bridge.value?.mode, () => bridge.value?.module],
  () => {
    refusal.value = null;
  },
);
watch(
  () => Boolean(state.value),
  (on) => {
    document.documentElement.classList.toggle("jd-on-timeline", on);
  },
  { immediate: true },
);

// What is drawn above the dock stands on it (overlay.css, panels.css).
const dock = ref<HTMLElement | null>(null);
const measure = () => {
  const height = dock.value?.offsetHeight ?? 0;
  document.documentElement.style.setProperty("--je-dock", height ? `${height + 4}px` : "0px");
};
const observer = new ResizeObserver(measure);
watch(dock, (element, before) => {
  if (before) observer.unobserve(before);
  if (element) observer.observe(element);
  else measure();
});

const resized = () => {
  width.value = window.innerWidth;
};
const typing = (target: EventTarget | null) =>
  target instanceof HTMLElement && target.matches("input:not([type=range]):not([type=checkbox]), textarea, select");
const keyed = (event: KeyboardEvent) => {
  if (!state.value || !(event.ctrlKey || event.metaKey) || typing(event.target)) return;
  const key = event.key.toLowerCase();
  const action = key === "y" || (key === "z" && event.shiftKey) ? "redo" : key === "z" ? "undo" : null;
  if (!action) return;
  event.preventDefault();
  event.stopPropagation();
  void send(action);
};
onMounted(() => {
  window.addEventListener("resize", resized);
  window.addEventListener("keydown", keyed, true);
});
onBeforeUnmount(() => {
  window.removeEventListener("resize", resized);
  window.removeEventListener("keydown", keyed, true);
  observer.disconnect();
});
</script>
