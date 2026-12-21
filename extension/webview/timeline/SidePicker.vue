<template>
  <div class="jd-picker-row">
  <div class="jd-segments jd-grow" role="radiogroup" @mouseleave="hover(null)">
    <button
      v-for="(label, key) in sides"
      :key="key"
      type="button"
      role="radio"
      :aria-checked="key === modelValue"
      :class="{ 'jd-picked': key === modelValue }"
      :title="`${label} of ${beam}`"
      @mouseenter="hover(`${beam}.${key}`)"
      @click="key !== modelValue && emit('pick', String(key))"
    >
      {{ SHORT[key] ?? label }}
    </button>
  </div>
    <button
      v-if="stepId && field"
      type="button"
      class="jd-icon-button jd-pick-button"
      :class="{ 'jd-picked': picking }"
      :aria-pressed="picking"
      :title="picking ? 'Stop picking (Esc)' : `Pick a side of ${beam} in the view`"
      @click="picking ? stopPicking() : startPicking({ stepId: stepId!, field: field!, type: 'side', beam })"
    >
      <Crosshair class="size-4" />
    </button>
  </div>
  <small v-if="picking" class="jd-picking-hint">Click a side of {{ beam }} in the view{{ designer.picking?.label ? `: ${designer.picking.label}` : "" }} · Esc stops</small>
</template>

<script setup lang="ts">
/** Picks one of a beam's four long sides; pointing at one highlights it in the view. */
import { Crosshair } from "lucide-vue-next";
import { computed } from "vue";

import { isPicking, startPicking, stopPicking } from "./picking";
import { designer, hover } from "./state";

const SHORT: Record<string, string> = { ref: "Ref", front: "Front", opp: "Opp", back: "Back" };

const props = defineProps<{ modelValue: string; beam: string; stepId?: string; field?: string }>();
const picking = computed(() => Boolean(props.stepId && props.field && isPicking(props.stepId, props.field)));
const emit = defineEmits<{ pick: [value: string] }>();
const sides = computed(() => {
  const vocabulary = designer.state?.vocabulary;
  return vocabulary ? Object.fromEntries(vocabulary.order.sides.map((key) => [key, vocabulary.sides[key]])) : {};
});
</script>
