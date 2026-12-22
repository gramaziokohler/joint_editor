<template>
  <div class="jd-theme jd-trials" role="dialog" aria-label="Trials">
    <div class="jd-row">
      <strong class="jd-grow">Trials</strong>
      <span class="jd-trials-count" :title="SUMMARY_HELP">{{ summary }}</span>
      <button v-if="trials.status === 'running'" class="jd-button" @click="send('trials_stop')">Stop</button>
      <button v-else class="jd-button jd-primary" @click="send('trials_run')">{{ trials.status === "idle" ? "Run trials" : "Run again" }}</button>
      <button class="jd-tool" title="Close" @click="emit('close')"><X class="size-4" /></button>
    </div>

    <p v-if="trials.status === 'idle'" class="jd-hint">
      Runs the joint on every Fixture and on more situations (sharper angles, slopes, rolled beams, other sections), with
      each parameter at its low and its high. Green means it ran; whether it is a good joint there is for you to see.
    </p>
    <p v-else-if="trials.status === 'stale'" class="jd-error">The code changed since they ran: run them again.</p>
    <p v-else-if="trials.status === 'stopped'" class="jd-hint">Stopped. What ran is below.</p>

    <div v-if="viewing" class="jd-banner">
      <span>Drawing <strong>{{ viewingLabel }}</strong></span>
      <button class="jd-button" @click="send('trials_back')">Back</button>
    </div>

    <div v-if="trials.rows.length" class="jd-trials-scroll">
      <table class="jd-trials-table">
        <thead>
          <tr>
            <th />
            <th v-for="column in trials.columns" :key="column.id" scope="col" :title="column.label">{{ column.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in visibleRows" :key="row.id">
            <th scope="row" :title="KIND[row.kind]">{{ row.name }}</th>
            <td v-for="column in trials.columns" :key="column.id">
              <button
                type="button"
                class="jd-trial"
                :aria-pressed="isViewing(row.id, column.id)"
                :disabled="!cell(row.id, column.id)"
                :title="tooltip(row.name, column.label, cell(row.id, column.id))"
                @click="send('trials_view', { row: row.id, column: column.id })"
              >
                <span class="jd-dot" :class="`jd-dot-${cell(row.id, column.id)?.status ?? 'pending'}`" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <label v-if="failing < trials.rows.length && failing > 0" class="jd-trials-filter">
      <input v-model="onlyFailing" type="checkbox" /> Only the Fixtures where something failed
    </label>
  </div>
</template>

<script setup lang="ts">
/** The joint's trials (ADR-0025): a grid of Fixtures by parameter values, each cell how the joint
 * came out there. A cell is drawn in the view when clicked, until a Fixture of the strip is. */
import { X } from "lucide-vue-next";
import { computed, ref } from "vue";

import { send, type TrialCell, type Trials } from "./state";

const props = defineProps<{ trials: Trials }>();
const emit = defineEmits<{ close: [] }>();
const onlyFailing = ref(false);

const SUMMARY_HELP = "Trials that ran without an error, of those run so far";
const KIND = { own: "In the module's .fixture.json", stock: "On the strip", preset: "Only tried here" } as const;

function cell(row: string, column: string): TrialCell | undefined {
  return props.trials.cells[row]?.[column];
}

const failedRows = computed(
  () => new Set(props.trials.rows.filter((row) => Object.values(props.trials.cells[row.id] ?? {}).some((one) => one.status === "error")).map((row) => row.id)),
);
const failing = computed(() => failedRows.value.size);
const visibleRows = computed(() => (onlyFailing.value ? props.trials.rows.filter((row) => failedRows.value.has(row.id)) : props.trials.rows));

const summary = computed(() => {
  const all = Object.values(props.trials.cells).flatMap((row) => Object.values(row));
  if (!all.length) return "";
  const ok = all.filter((one) => one.status === "ok").length;
  const of = props.trials.status === "running" ? ` (${props.trials.done}/${props.trials.total})` : "";
  return `${ok}/${all.length} ran${of}`;
});

const viewing = computed(() => props.trials.viewing);
const viewingLabel = computed(() => {
  if (!viewing.value) return "";
  const [rowId, columnId] = viewing.value;
  const row = props.trials.rows.find((one) => one.id === rowId)?.name ?? rowId;
  const column = props.trials.columns.find((one) => one.id === columnId)?.label ?? columnId;
  return `${row}, ${column}`;
});

function isViewing(row: string, column: string) {
  return viewing.value?.[0] === row && viewing.value?.[1] === column;
}

function tooltip(row: string, column: string, found: TrialCell | undefined) {
  const outcome = !found ? "Not run yet" : found.status === "ok" ? "The joint runs" : found.message ?? "The joint fails";
  return `${row}, ${column}\n${outcome}\nClick to draw it`;
}
</script>
