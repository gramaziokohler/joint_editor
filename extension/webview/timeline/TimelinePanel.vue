<template>
  <section v-if="state" class="jd-timeline" aria-label="Timeline">
    <div class="jd-timeline-tools">
      <button class="jd-tool" title="Undo (Ctrl+Z)" :disabled="!state.canUndo" @click="send('undo')"><Undo2 class="size-4" /></button>
      <button class="jd-tool" title="Redo (Ctrl+Y)" :disabled="!state.canRedo" @click="send('redo')"><Redo2 class="size-4" /></button>
    </div>
    <div class="jd-timeline-add">
      <button ref="addButton" class="jd-add-button" :aria-expanded="adding" :title="state.beam ? `Add a step to ${state.beam}` : 'Add a step'" @click="toggleMenu">
        <Plus class="size-4" />
      </button>
      <button v-if="state.beam" class="jd-tool jd-for-beam" :title="`New steps go on ${state.beam}. Click to let go of it.`" @click="send('beam')">
        <span class="jd-swatch" :style="{ background: roleColor(state.beam) }" />{{ state.beam }}<X class="size-3.5" />
      </button>
      <Teleport to="body">
      <div v-if="adding" class="jd-catalogue-backdrop" @click="adding = false" />
      <div v-if="adding" class="jd-theme jd-add-menu jd-catalogue" role="menu" :style="menuStyle" @keydown.escape="adding = false">
        <label class="jd-catalogue-search">
          <Search class="size-4" />
          <input ref="search" v-model="query" placeholder="Find a step: cut, plane, distance…" aria-label="Find a step" @keydown.enter="addFirst" />
        </label>
        <div class="jd-catalogue-columns">
          <section v-for="category in shown" :key="category.key" :style="{ '--jd-category': CATEGORY_COLORS[category.key] }">
            <h5 :title="category.help">{{ category.label }}</h5>
            <button
              v-for="kind in category.kinds"
              :key="kind.key"
              role="menuitem"
              :title="kind.help"
              @mouseenter="pointed = kind.key"
              @focus="pointed = kind.key"
              @click="add(kind.key)"
            >
              <component :is="STEP_ICONS[kind.key]" class="size-4" />
              {{ kind.label }}
            </button>
            <p v-if="!category.kinds.length" class="jd-catalogue-none">None found</p>
          </section>
        </div>
        <footer>
          <template v-if="pointedKind">
            <strong>{{ pointedKind.label }}</strong>: {{ pointedKind.help }}
            <em v-if="pointedKind.makes"> Later steps use what it makes by name.</em>
          </template>
          <template v-else>Added {{ state.beam ? `to ${state.beam}, ` : "" }}after the selected step. Point at a step to read what it does.</template>
          <button v-if="shown.length < catalogue.length" class="jd-tool" @click="everything = true">Planes, measurements and anchors…</button>
        </footer>
      </div>
      </Teleport>
    </div>

    <ol
      class="jd-steps"
      @dragover.prevent="dragOver($event, steps.length)"
      @drop.prevent="drop"
      @click.self="send('select', null)"
    >
      <template v-for="(step, index) in steps" :key="step.id">
        <li v-if="gap === index && dragging" class="jd-gap" aria-hidden="true" />
        <li v-if="markerAt === index" class="jd-marker" draggable="true" title="Timeline marker: steps after it are rolled back. Drag it." @dragstart="dragStart($event, 'marker')" @dragend="dragEnd" />
        <li
          class="jd-step"
          :class="[
            `jd-${status(step)}`,
            { 'jd-selected': step.id === state.selected, 'jd-rolled-back': markerAt !== null && index >= markerAt },
          ]"
          :style="{ '--jd-category': categoryColor(step) }"
          draggable="true"
          :title="tooltip(step, index)"
          @click="send('select', { id: step.id })"
          @dragstart="dragStart($event, step.id)"
          @dragend="dragEnd"
          @dragover.prevent.stop="dragOverStep($event, index)"
          @drop.prevent.stop="drop"
        >
          <div class="jd-card-head">
            <span class="jd-step-number">{{ index + 1 }}</span>
            <component :is="STEP_ICONS[step.kind]" class="size-4 jd-card-icon" />
            <span class="jd-step-label">{{ step.label }}</span>
            <TriangleAlert v-if="status(step) === 'error'" class="size-3.5 jd-step-alert" />
            <EyeOff v-else-if="step.suppressed" class="size-3.5 jd-card-muted" />
          </div>
          <div class="jd-card-body">
            <code v-if="output(step)" class="jd-card-output" :title="`What it makes public: self.${output(step)!.name}`">
              {{ output(step)!.name }}<span v-if="output(step)!.value" class="jd-card-value"> = {{ output(step)!.value }}</span>
            </code>
            <span v-for="role in beamsOf(step)" :key="role" class="jd-card-beam" :title="`Works on ${role}`">
              <span class="jd-swatch" :style="{ background: roleColor(role) }" />{{ role }}
            </span>
          </div>
          <div v-if="usesOf(step).length" class="jd-card-uses" :title="`Uses ${usesOf(step).join(', ')}`">
            <span>uses</span>
            <code v-for="name in usesOf(step)" :key="name">{{ name }}</code>
          </div>
        </li>
      </template>
      <li v-if="gap === steps.length && dragging" class="jd-gap" aria-hidden="true" />
      <li v-if="markerAt === null" class="jd-marker jd-marker-end" draggable="true" title="Timeline marker: drag it back to roll back the steps after it" @dragstart="dragStart($event, 'marker')" @dragend="dragEnd" />
      <li v-if="!steps.length" class="jd-empty">
        Click a beam and add a step with + : planes and points to build on, measurements, then the cuts, laps and pockets that use them.
      </li>
    </ol>
  </section>
</template>

<script setup lang="ts">
import { EyeOff, Plus, Redo2, Search, TriangleAlert, Undo2, X } from "lucide-vue-next";
import { computed, nextTick, ref } from "vue";

import { CATEGORY_COLORS, STEP_ICONS } from "./icons";
import { designer, roleColor, send, type Step } from "./state";

const state = computed(() => designer.state);
const steps = computed(() => state.value?.design.steps ?? []);
const markerAt = computed(() => state.value?.design.marker ?? null);

const adding = ref(false);
const addButton = ref<HTMLElement | null>(null);
const menuStyle = ref<Record<string, string>>({});

const query = ref("");
const pointed = ref<string | null>(null);
const search = ref<HTMLInputElement | null>(null);

/** The kinds of step by category, as found by the search. */
const catalogue = computed(() => {
  const vocabulary = state.value?.vocabulary;
  if (!vocabulary) return [];
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return vocabulary.order.categories.map((key) => {
    const category = vocabulary.categories[key];
    return {
      key,
      label: category.label,
      help: category.help,
      kinds: vocabulary.order.stepKinds
        .map((kindKey) => ({ key: kindKey, ...vocabulary.stepKinds[kindKey] }))
        .filter((kind) => kind.category === key)
        .filter((kind) => words.every((word) => `${kind.label} ${kind.help} ${category.label}`.toLowerCase().includes(word))),
    };
  });
});

/** With a beam chosen, what can be done to it comes first; the rest is a click or a search away. */
const everything = ref(false);
const shown = computed(() => {
  if (!state.value?.beam || everything.value || query.value.trim()) return catalogue.value;
  return catalogue.value.filter((category) => category.kinds.some((kind) => kind.fields.some((field) => field.key === "beam"))).reverse();
});

const pointedKind = computed(() => (pointed.value ? state.value?.vocabulary.stepKinds[pointed.value] : null));

/** The menu opens above the + button; it lives outside the panel, which would clip it. */
function toggleMenu() {
  const box = addButton.value?.getBoundingClientRect();
  const width = Math.min(820, window.innerWidth - 24);
  if (box) menuStyle.value = { left: `${Math.max(12, Math.min(box.left, window.innerWidth - width - 12))}px`, bottom: `${window.innerHeight - box.top + 6}px`, width: `${width}px` };
  adding.value = !adding.value;
  query.value = "";
  everything.value = false;
  pointed.value = null;
  if (adding.value) nextTick(() => search.value?.focus());
}

/** Enter adds the best match: one whose name has the words, before one whose help has them. */
function addFirst() {
  const found = shown.value.flatMap((category) => category.kinds);
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const byName = found.find((kind) => words.every((word) => kind.label.toLowerCase().includes(word)));
  const first = byName ?? found[0];
  if (first) add(first.key);
}
const dragging = ref<string | null>(null); // a step id, or "marker"
const gap = ref<number | null>(null); // where it would go: before steps[gap]

function add(kind: string) {
  adding.value = false;
  send("add_step", { kind, beam: state.value?.beam });
}

function kindOf(step: Step) {
  return state.value?.vocabulary.stepKinds[step.kind];
}

function categoryColor(step: Step) {
  return CATEGORY_COLORS[kindOf(step)?.category ?? ""] ?? "#888";
}

/** What the step makes public (a property of the joint), and its value if it is a number. */
function output(step: Step) {
  const kind = kindOf(step);
  if (!kind?.makes || !step.fields.name) return null;
  const result = state.value?.results[step.id];
  const unit = step.kind === "angle" ? "°" : " mm";
  return { name: String(step.fields.name), value: result === undefined ? "" : `${result}${unit}` };
}

/** The beams the step works on. */
function beamsOf(step: Step) {
  const fields = kindOf(step)?.fields ?? [];
  return fields.filter((field) => field.type === "role").map((field) => String(step.fields[field.key])).filter(Boolean);
}

/** The parameters, measurements, planes and points of earlier steps it uses. */
function usesOf(step: Step) {
  return state.value?.uses[step.id] ?? [];
}

function status(step: Step) {
  return state.value?.status[step.id] ?? "ok";
}

function tooltip(step: Step, index: number) {
  const kind = state.value?.vocabulary.stepKinds[step.kind]?.label ?? step.kind;
  const error = state.value?.errors[step.id];
  const notes: Record<string, string> = {
    inactive: "Did nothing: its condition is false",
    not_reached: "Not run: an earlier step failed",
    skipped: step.suppressed ? "Suppressed" : "Rolled back: after the marker",
  };
  const note = error ?? notes[status(step)] ?? "";
  return `${index + 1}. ${kind}: ${step.label}${note ? `\n${note}` : ""}\nDrag to reorder`;
}

function dragStart(event: DragEvent, what: string) {
  dragging.value = what;
  event.dataTransfer?.setData("text/plain", what);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}

function dragEnd() {
  dragging.value = null;
  gap.value = null;
}

function dragOver(_event: DragEvent, index: number) {
  if (dragging.value) gap.value = index;
}

function dragOverStep(event: DragEvent, index: number) {
  if (!dragging.value) return;
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
  gap.value = event.clientX > box.left + box.width / 2 ? index + 1 : index;
}

function drop() {
  const what = dragging.value;
  const at = gap.value;
  dragEnd();
  if (what === null || at === null) return;
  if (what === "marker") {
    send("set_marker", { index: at >= steps.value.length ? null : at });
    return;
  }
  const from = steps.value.findIndex((step) => step.id === what);
  if (from < 0) return;
  const to = at > from ? at - 1 : at;
  if (to !== from) send("move_step", { id: what, to });
}
</script>
