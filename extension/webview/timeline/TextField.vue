<template>
  <input
    ref="input"
    class="jd-input"
    :class="{ 'jd-invalid': invalid, 'jd-mono': mono }"
    :value="modelValue"
    :placeholder="placeholder"
    :title="title"
    :disabled="disabled"
    spellcheck="false"
    @change="commit"
    @keydown.enter="($event.target as HTMLInputElement).blur()"
    @keydown.escape="revert"
  />
</template>

<script setup lang="ts">
/** A text field that sends its value when done (Enter, or leaving it), not on each key:
 * every change regenerates and reruns the joint. Escape puts back Python's value, and so
 * does every state Python sends: a value it refused or rewrote doesn't stay typed. */
import { ref, watch } from "vue";

import { designer } from "./state";

const props = defineProps<{
  modelValue: string | number;
  invalid?: boolean;
  mono?: boolean;
  disabled?: boolean;
  placeholder?: string;
  title?: string;
}>();
const emit = defineEmits<{ commit: [value: string] }>();
const input = ref<HTMLInputElement>();

watch(
  () => designer.version,
  () => {
    const element = input.value;
    if (element && document.activeElement !== element) element.value = String(props.modelValue);
  },
);

function commit(event: Event) {
  const value = (event.target as HTMLInputElement).value;
  if (value !== String(props.modelValue)) emit("commit", value);
}

function revert(event: Event) {
  const element = event.target as HTMLInputElement;
  element.value = String(props.modelValue);
  element.blur();
}
</script>
