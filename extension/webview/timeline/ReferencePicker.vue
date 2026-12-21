<template>
  <div class="jd-picker">
    <div class="jd-picker-row">
      <button
        v-if="!picking"
        ref="button"
        type="button"
        class="jd-picker-button"
        :class="{ 'jd-invalid': !current }"
        :title="help"
        @click="toggle"
        @mouseenter="hover(modelValue)"
        @mouseleave="open || hover(null)"
      >
        <span class="jd-swatch" :style="{ background: current?.color ?? 'transparent', borderColor: current?.color ?? '#e34948' }" />
        <span class="jd-picker-text">
          <template v-if="current">
            <small>{{ current.group }}</small>
            {{ current.label }}
          </template>
          <template v-else>{{ modelValue || "Choose…" }} (not there)</template>
        </span>
        <ChevronDown class="size-4 jd-picker-chevron" />
      </button>
      <div v-else class="jd-picker-button jd-picking" role="status">
        <span class="jd-picker-text">
          <small>Click in the view{{ shiftHint }} · Esc stops</small>
          {{ designer.picking?.label || "…" }}
        </span>
      </div>
      <button
        type="button"
        class="jd-icon-button jd-pick-button"
        :class="{ 'jd-picked': picking }"
        :aria-pressed="picking"
        :title="picking ? 'Stop picking (Esc)' : 'Pick it in the view'"
        @click="picking ? stopPicking() : startPicking({ stepId, field, type })"
      >
        <Crosshair class="size-4" />
      </button>
    </div>
    <Teleport to="body">
      <div v-if="open" class="jd-picker-backdrop" @click="close" />
      <div v-if="open" class="jd-theme jd-picker-menu" :style="place" role="listbox" @mouseleave="hover(null)">
        <template v-for="group in groups" :key="group.label">
          <small class="jd-picker-group">
            <span class="jd-swatch" :style="{ background: group.color }" />
            {{ group.label }}
          </small>
          <button
            v-for="option in group.options"
            :key="option.value"
            type="button"
            role="option"
            :aria-selected="option.value === modelValue"
            :class="{ 'jd-picked': option.value === modelValue }"
            @mouseenter="hover(option.value)"
            @click="pick(option.value)"
          >
            {{ option.label }}
          </button>
        </template>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
/** Picks what a step's reference field names: a beam's side, axis or axis end, the joint, a
 * world axis, or a plane or point made earlier - each beam's in its colour. Pointing at an
 * option highlights it in the view. */
import { ChevronDown, Crosshair } from "lucide-vue-next";
import { computed, ref } from "vue";

import { isPicking, startPicking, stopPicking } from "./picking";
import { designer, hover, roleColor } from "./state";

const MADE_COLOR = "#7e57c2";

const props = defineProps<{
  modelValue: string;
  stepId: string;
  /** The field's key, to pick it in the view */
  field: string;
  help?: string;
  /** The field's type: plane, point, pivot, place, direction or axis */
  type: string;
}>();
const emit = defineEmits<{ pick: [value: string] }>();

const open = ref(false);
const picking = computed(() => isPicking(props.stepId, props.field));
const shiftHint = computed(() => (props.type === "direction" || props.type === "axis" ? " (Shift: a beam's axis)" : ""));
const button = ref<HTMLButtonElement>();
const place = ref<Record<string, string>>({});

interface Option {
  value: string;
  label: string;
}

/** What each type of field accepts, as the references' types ("axis": a direction). */
const ACCEPTS: Record<string, string[]> = {
  plane: ["plane"],
  point: ["point"],
  pivot: ["point"],
  place: ["plane", "point"],
  direction: ["axis", "plane"],
  axis: ["axis", "plane"],
};

const groups = computed(() => {
  const state = designer.state;
  const accepted = ACCEPTS[props.type] ?? ["plane"];
  const isDirection = props.type === "direction" || props.type === "axis";
  const options = (state?.references[props.stepId] ?? []).filter(([, , type]) => accepted.includes(type));
  const named = ([value, label, type]: [string, string, string]): Option => {
    const text = label.includes(": ") ? label.split(": ").slice(1).join(": ") : label;
    return { value, label: isDirection && type === "plane" ? `${text}: its normal` : text };
  };
  const result: { label: string; color: string; options: Option[] }[] = [];
  if (props.type === "direction") {
    result.push({
      label: "This plane",
      color: MADE_COLOR,
      options: [
        { value: "-normal", label: "Against its normal (into a beam's side)" },
        { value: "normal", label: "Its normal (out of a beam's side)" },
      ],
    });
  }
  if (props.type === "pivot") {
    result.push({ label: "This plane", color: MADE_COLOR, options: [{ value: "nearest", label: "Its point nearest the joint" }] });
  }
  const joint = options.filter(([value]) => value === "joint").map(named);
  if (joint.length) result.push({ label: "Joint", color: "#eb6834", options: joint });
  for (const role of state?.design.roles ?? []) {
    const mine = options.filter(([value]) => value.startsWith(`${role}.`)).map(named);
    if (mine.length) result.push({ label: role, color: roleColor(role), options: mine });
  }
  if (isDirection) {
    result.push({
      label: "World",
      color: "#888",
      options: ["x", "y", "z"].map((axis) => ({ value: `world.${axis}`, label: `World ${axis.toUpperCase()}` })),
    });
  }
  const made = options.filter(([value]) => value.startsWith("@")).map((option) => {
    const { value, label } = named(option);
    return { value, label: `${label}  (${value.slice(1)})` };
  });
  if (made.length) result.push({ label: "Made before", color: MADE_COLOR, options: made });
  return result;
});

const current = computed(() => {
  for (const group of groups.value) {
    const option = group.options.find((o) => o.value === props.modelValue);
    if (option) return { group: group.label, label: option.label, color: group.color };
  }
  return null;
});

function toggle() {
  if (open.value) return close();
  const rect = button.value!.getBoundingClientRect();
  const below = window.innerHeight - rect.bottom;
  place.value = {
    left: `${rect.left}px`,
    width: `${rect.width}px`,
    ...(below > 260 ? { top: `${rect.bottom + 4}px`, maxHeight: `${below - 16}px` } : { bottom: `${window.innerHeight - rect.top + 4}px`, maxHeight: `${rect.top - 16}px` }),
  };
  open.value = true;
}

function close() {
  open.value = false;
  hover(null);
}

function pick(value: string) {
  close();
  if (value !== props.modelValue) emit("pick", value);
}
</script>
