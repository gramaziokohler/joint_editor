<template>
  <div class="jd-fixtures" aria-label="Fixtures">
    <span class="jd-fixtures-title" :title="SUMMARY_HELP">Fixtures{{ summary }}</span>
    <div class="jd-fixture-list" role="radiogroup" aria-label="The Fixture the joint is drawn on">
      <button
        v-for="row in fixtures.list"
        :key="row.id"
        type="button"
        role="radio"
        class="jd-fixture"
        :aria-checked="row.id === fixtures.chosen"
        :title="tooltip(row)"
        @click="send('fixture', { id: row.id })"
      >
        <span class="jd-dot" :class="`jd-dot-${row.status}`" />
        {{ row.name }}
      </button>
    </div>
    <button class="jd-tool" title="Duplicate this Fixture, to change the copy" :disabled="!form" @click="duplicate"><Copy class="size-4" /></button>
    <button class="jd-tool" :aria-expanded="open" title="This Fixture's beams" :disabled="!form" @click="toggle('form')"><SlidersHorizontal class="size-4" /></button>
    <button class="jd-tool" :aria-expanded="trialsOpen" title="Trials: the joint on many more situations, at each parameter's low and high" @click="toggle('trials')">
      <FlaskConical class="size-4" />
      <span v-if="trials.status === 'running'">{{ trials.done }}/{{ trials.total }}</span>
    </button>
  </div>

  <TrialsGrid v-if="trialsOpen" :trials="trials" @close="trialsOpen = false" />

  <div v-if="open && form" class="jd-theme jd-fixture-form" role="dialog" aria-label="Fixture">
    <div v-if="form.own" class="jd-row">
      <TextField class="jd-grow" :model-value="form.name" title="The Fixture's name" @commit="send('fixture_rename', { name: $event })" />
      <button class="jd-tool jd-danger" title="Delete this Fixture" @click="send('fixture_remove')"><Trash2 class="size-4" /></button>
    </div>
    <div v-else class="jd-row">
      <strong class="jd-grow">{{ form.name }}</strong>
      <button class="jd-button jd-primary" @click="duplicate">Duplicate to change</button>
    </div>
    <template v-if="form.angle !== null">
      <label class="jd-fixture-row">
        <span>Angle °</span>
        <TextField class="jd-wide" :disabled="!form.own" :model-value="form.angle" title="Between the two beams" @commit="set('angle', $event)" />
      </label>
      <label class="jd-fixture-row">
        <span>Slope °</span>
        <TextField class="jd-wide" :disabled="!form.own" :model-value="form.slope ?? 0" title="How steeply the first beam leans" @commit="set('slope', $event)" />
      </label>
    </template>
    <div v-for="(beam, index) in form.beams" :key="index" class="jd-fixture-row">
      <span class="jd-step-label" :title="`${beam.role}: width × height, mm`">{{ beam.role }}</span>
      <TextField :disabled="!form.own" :model-value="beam.width" title="Width, mm" @commit="set('width', $event, index)" />
      <span>×</span>
      <TextField :disabled="!form.own" :model-value="beam.height" title="Height, mm" @commit="set('height', $event, index)" />
    </div>
    <p v-if="chosen?.message" class="jd-error">{{ chosen.message }}</p>
    <p v-if="form.own" class="jd-hint">Saved in the module's .fixture.json, where its axes can be edited too.</p>
  </div>
</template>

<script setup lang="ts">
/** The Fixtures the joint is tried against (ADR-0019): how it came out on each, the one it is
 * drawn on, and the beams of that one. They are there for hand-written joints too. */
import { Copy, FlaskConical, SlidersHorizontal, Trash2 } from "lucide-vue-next";
import { computed, ref } from "vue";

import { designer, send, type BridgeState, type FixtureRow } from "./state";
import TextField from "./TextField.vue";
import TrialsGrid from "./TrialsGrid.vue";

const props = defineProps<{ fixtures: BridgeState["fixtures"]; trials: BridgeState["trials"] }>();
const open = ref(false);
const trialsOpen = ref(false);

/** The form and the trials share the corner they open in: one at a time. */
function toggle(which: "form" | "trials") {
  const opening = which === "form" ? !open.value : !trialsOpen.value;
  open.value = which === "form" && opening;
  trialsOpen.value = which === "trials" && opening;
}
const form = computed(() => props.fixtures.form);
const chosen = computed(() => props.fixtures.list.find((row) => row.id === props.fixtures.chosen));

const SUMMARY_HELP = "The joint is run on each of them. A green one ran without an error; whether it is a good joint there is for you to see.";
const summary = computed(() => {
  const done = props.fixtures.list.filter((row) => row.status !== "pending");
  const ok = done.filter((row) => row.status === "ok").length;
  return done.length ? ` ${ok}/${props.fixtures.list.length}` : "";
});

function tooltip(row: FixtureRow) {
  const outcome = { ok: "The joint runs on it", error: row.message ?? "The joint fails on it", pending: "Being tried" }[row.status];
  return `${outcome}${row.own ? "" : "\nShips with Joint Editor"}`;
}

async function duplicate() {
  await send("fixture_copy");
  open.value = true;
  trialsOpen.value = false;
}

function set(field: string, text: string, index?: number) {
  const value = Number(text.trim().replace(",", "."));
  if (text.trim() && Number.isFinite(value)) {
    void send("fixture_set", { field, value, index });
    return;
  }
  designer.notice = `${text || "nothing"} is not a number`;
  designer.version += 1; // puts the field back
}
</script>
