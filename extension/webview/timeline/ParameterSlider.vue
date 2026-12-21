<template>
  <div class="jd-slider">
    <TextField
      class="jd-bound"
      :model-value="parameter.min"
      mono
      :placeholder="format(range.low)"
      :title="`Minimum: the joint refuses less${parameter.min ? '' : ' (empty: no minimum; the slider starts at ' + format(range.low) + ')'}`"
      @commit="emit('set', 'min', $event)"
    />
    <input
      type="range"
      class="jd-grow"
      :min="range.low"
      :max="range.high"
      :step="step"
      :value="shown"
      :disabled="!isNumber"
      :title="isNumber ? `Drag to try values of ${parameter.name}` : 'An expression: type a number to use the slider'"
      @input="drag(Number(($event.target as HTMLInputElement).value))"
      @change="drop"
    />
    <TextField
      class="jd-bound"
      :model-value="parameter.max"
      mono
      :placeholder="format(range.high)"
      :title="`Maximum: the joint refuses more${parameter.max ? '' : ' (empty: no maximum; the slider ends at ' + format(range.high) + ')'}`"
      @commit="emit('set', 'max', $event)"
    />
  </div>
</template>

<script setup lang="ts">
/** A parameter's slider, between its minimum and maximum (or a range around its value).
 *
 * Each value is a whole rerun of the joint, so while dragging it sends a value, waits for
 * Python's state, then sends the latest: the view keeps up as fast as Python can. */
import { computed, ref, watch } from "vue";

import { designer, type Parameter } from "./state";
import TextField from "./TextField.vue";

const props = defineProps<{ parameter: Parameter }>();
const emit = defineEmits<{ set: [field: string, value: string]; slide: [value: string] }>();

const dragging = ref<number | null>(null);
let waiting = false;
let latest: number | null = null;

const value = computed(() => Number(props.parameter.expression));
const isNumber = computed(() => props.parameter.expression.trim() !== "" && Number.isFinite(value.value));
const shown = computed(() => dragging.value ?? (isNumber.value ? value.value : range.value.low));
const step = computed(() => (props.parameter.kind === "number" ? 0.1 : props.parameter.kind === "angle" ? 1 : 0.5));

/** The slider's ends: the parameter's minimum and maximum, or around its value. */
const range = computed(() => {
  const min = props.parameter.min.trim() === "" ? NaN : Number(props.parameter.min);
  const max = props.parameter.max.trim() === "" ? NaN : Number(props.parameter.max);
  const current = isNumber.value ? value.value : 0;
  const angle = props.parameter.kind === "angle";
  let low = Number.isFinite(min) ? min : angle ? Math.min(-90, current) : Math.min(0, current);
  let high = Number.isFinite(max) ? max : angle ? Math.max(90, current) : Math.max(current * 2, current + 10, low + 10);
  if (high <= low) high = low + 1;
  return { low, high };
});

function format(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function drag(next: number) {
  dragging.value = next;
  latest = next;
  if (!waiting) flush();
}

function flush() {
  if (latest === null) return;
  const next = latest;
  latest = null;
  waiting = true;
  emit("slide", format(next));
}

function drop() {
  if (latest !== null && !waiting) flush();
}

// Each state from Python: the last value is through; send the newest, or stop dragging
watch(
  () => designer.version,
  () => {
    waiting = false;
    if (latest !== null) flush();
    else dragging.value = null;
  },
);
</script>
