<template>
  <div v-if="state" class="jd-panel">
    <p v-if="!step" class="jd-hint">
      Select a step in the timeline, or add one with + . Each step becomes lines of the
      joint's code; the preview runs that code on the test beams.
    </p>
    <template v-else>
      <header class="jd-step-header">
        <component :is="STEP_ICONS[step.kind]" class="size-4" :style="{ color: CATEGORY_COLORS[kind?.category ?? ''] }" />
        <strong>{{ kind?.label }}</strong>
        <TextField class="jd-grow" :model-value="step.label" title="The step's name in the timeline and in the code's comments" @commit="set('label', $event)" />
      </header>
      <p class="jd-hint">{{ kind?.help }}</p>
      <p v-if="error" class="jd-error" role="alert">{{ error }}</p>
      <p v-else-if="note" class="jd-note">{{ note }}</p>

      <section v-for="section in sections" :key="section.name" class="jd-section">
        <h4>{{ section.name }}</h4>
        <div class="jd-section-fields" :class="{ 'jd-box': section.name === 'Box' }">
          <template v-for="field in section.fields" :key="field.key">
            <!-- the beam it applies on -->
            <span v-if="field.type === 'role' && field.label !== section.name" class="jd-field-label">{{ field.label }}</span>
            <div v-if="field.type === 'role'" class="jd-segments jd-beams" role="radiogroup" :aria-label="field.label">
              <button
                v-for="role in state.design.roles"
                :key="role"
                type="button"
                role="radio"
                :aria-checked="role === value(field)"
                :class="{ 'jd-picked': role === value(field) }"
                :style="role === value(field) ? { borderColor: roleColor(role), background: `color-mix(in srgb, ${roleColor(role)} 30%, transparent)` } : {}"
                @click="role !== value(field) && set(field.key, role)"
              >
                <span class="jd-swatch" :style="{ background: roleColor(role) }" />
                {{ role }}
              </button>
            </div>

            <div v-else-if="field.type === 'roles'" class="jd-segments jd-beams" role="group" :aria-label="field.label" :title="field.help">
              <button
                v-for="role in state.design.roles"
                :key="role"
                type="button"
                :aria-pressed="chosen(field).includes(role)"
                :class="{ 'jd-picked': chosen(field).includes(role) }"
                :style="chosen(field).includes(role) ? { borderColor: roleColor(role), background: `color-mix(in srgb, ${roleColor(role)} 30%, transparent)` } : {}"
                @click="toggle(field, role)"
              >
                <span class="jd-swatch" :style="{ background: roleColor(role) }" />
                {{ role }}
              </button>
            </div>

            <div v-else-if="field.type === 'side'" class="jd-field">
              <span>{{ field.label }} <em>of {{ beam }}</em></span>
              <SidePicker :model-value="String(value(field))" :beam="beam" :step-id="step.id" :field="field.key" @pick="set(field.key, $event)" />
            </div>

            <div v-else-if="REFERENCE_TYPES.includes(field.type)" class="jd-field">
              <span>{{ field.label }}</span>
              <ReferencePicker :model-value="String(value(field))" :step-id="step.id" :field="field.key" :help="field.help" :type="field.type" @pick="set(field.key, $event)" />
            </div>

            <fieldset v-else-if="field.type === 'choice'" class="jd-field jd-choice">
              <span>{{ field.label }}</span>
              <label v-for="[option, label] in field.options" :key="option" class="jd-check">
                <input type="radio" :name="`${step.id}-${field.key}`" :checked="value(field) === option" @change="set(field.key, option)" />
                {{ label }}
              </label>
            </fieldset>

            <label v-else-if="field.type === 'bool'" class="jd-check">
              <input type="checkbox" :checked="Boolean(value(field))" @change="set(field.key, ($event.target as HTMLInputElement).checked)" />
              {{ field.label }}
            </label>

            <label v-else-if="field.type === 'expression'" class="jd-field">
              <span>{{ field.label }}</span>
              <span class="jd-row">
                <TextField
                  class="jd-grow"
                  :model-value="String(value(field))"
                  mono
                  :invalid="!String(value(field)).trim()"
                  placeholder="a number or expression"
                  :title="EXPRESSION_HELP"
                  @commit="set(field.key, $event)"
                />
                <span v-if="field.unit" class="jd-unit">{{ field.unit }}</span>
              </span>
              <small v-if="worked(field)" class="jd-value">= {{ worked(field) }} {{ field.unit }}</small>
            </label>

            <label v-else class="jd-field">
              <span>{{ field.label }}</span>
              <TextField :model-value="String(value(field))" mono :title="field.help || 'A Python name: the property in the code'" @commit="set(field.key, $event)" />
              <small v-if="result" class="jd-result">{{ result }}</small>
            </label>
          </template>
        </div>
      </section>

      <section v-if="state.machining.length" class="jd-section">
        <h4>Machining (BTLx)</h4>
        <div v-for="(processing, number) in state.machining" :key="number" class="jd-machining">
          <span class="jd-machining-title">
            <span class="jd-swatch" :style="{ background: roleColor(processing.beam) }" />
            {{ processing.kind }} on {{ processing.beam }}
          </span>
          <dl>
            <template v-for="[name, shownValue] in processing.values" :key="name">
              <dt>{{ name }}</dt>
              <dd>{{ shownValue }}</dd>
            </template>
          </dl>
        </div>
      </section>

      <section class="jd-section">
        <h4>Only if</h4>
        <TextField :model-value="step.condition" mono placeholder="always (e.g. mill_depth > 0)" :title="EXPRESSION_HELP" @commit="set('condition', $event)" />
      </section>

      <div class="jd-actions">
        <button :title="step.suppressed ? 'Use it again' : 'Leave it out, without deleting it'" @click="set('suppressed', !step.suppressed)">
          <EyeOff v-if="!step.suppressed" class="size-4" />
          <Eye v-else class="size-4" />
          {{ step.suppressed ? "Unsuppress" : "Suppress" }}
        </button>
        <button title="Roll the timeline back to before this step" @click="send('set_marker', { index })">
          <StepBack class="size-4" /> Roll back here
        </button>
        <button :disabled="index === 0" title="Earlier in the timeline" @click="send('move_step', { id: step.id, to: index - 1 })">
          <ChevronLeft class="size-4" />
        </button>
        <button :disabled="index === state.design.steps.length - 1" title="Later in the timeline" @click="send('move_step', { id: step.id, to: index + 1 })">
          <ChevronRight class="size-4" />
        </button>
        <button class="jd-danger" title="Delete the step" @click="send('remove_step', { id: step.id })">
          <Trash2 class="size-4" />
        </button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ChevronLeft, ChevronRight, Eye, EyeOff, StepBack, Trash2 } from "lucide-vue-next";
import { computed } from "vue";

import { CATEGORY_COLORS, STEP_ICONS } from "./icons";
import ReferencePicker from "./ReferencePicker.vue";
import SidePicker from "./SidePicker.vue";
import { designer, roleColor, selectedStep, send, type FieldSpec } from "./state";
import TextField from "./TextField.vue";

const REFERENCE_TYPES = ["plane", "point", "pivot", "place", "direction", "axis"];

const EXPRESSION_HELP =
  "A number, or an expression: parameters (mill_depth), measurements made before (distance_1), beam sizes (main_beam.width, .height, .side_depth), angle, + - * / ( ), min(), max(), sqrt(), sin() (degrees)";

const state = computed(() => designer.state);
const step = computed(() => selectedStep());
const index = computed(() => state.value?.design.steps.findIndex((s) => s.id === step.value?.id) ?? -1);
const kind = computed(() => (step.value ? state.value?.vocabulary.stepKinds[step.value.kind] : undefined));
const beam = computed(() => String(step.value?.fields.beam ?? ""));
const error = computed(() => (step.value ? state.value?.errors[step.value.id] : undefined));

const note = computed(() => {
  const status = step.value ? state.value?.status[step.value.id] : undefined;
  if (status === "inactive") return "It does nothing now: its condition is false.";
  if (status === "not_reached") return "Not run: an earlier step failed.";
  if (status === "skipped") return step.value?.suppressed ? "Suppressed: left out of the code." : "Rolled back: after the timeline's marker.";
  return "";
});

/** The fields, by section, in their order. A plane made from another plane can't be tilted (no axis). */
const sections = computed(() => {
  let fields = kind.value?.fields ?? [];
  if (step.value?.kind === "plane" && String(step.value.fields.base ?? "").startsWith("@")) {
    fields = fields.filter((field) => field.key !== "tilt");
  }
  const result: { name: string; fields: FieldSpec[] }[] = [];
  for (const field of fields) {
    const name = field.section || "Settings";
    let section = result.find((s) => s.name === name);
    if (!section) result.push((section = { name, fields: [] }));
    section.fields.push(field);
  }
  return result;
});

function value(field: FieldSpec) {
  return step.value?.fields[field.key] ?? "";
}

/** The beams a "roles" field names. */
function chosen(field: FieldSpec): string[] {
  const roles = value(field);
  return Array.isArray(roles) ? roles : [];
}

/** Adds a beam to a "roles" field, or takes it out (one stays: an anchor is on a beam). */
function toggle(field: FieldSpec, role: string) {
  const roles = chosen(field);
  const next = roles.includes(role) ? roles.filter((r) => r !== role) : state.value!.design.roles.filter((r) => r === role || roles.includes(r));
  if (next.length) set(field.key, next);
}

/** What the step made, for a measurement or a point: "= 100 mm", "at 0.0, 50.0, 0.0". */
const result = computed(() => {
  const id = step.value?.id;
  if (!id || !state.value) return "";
  const made = kind.value?.makes;
  if (made === "number" && state.value.results[id] !== undefined) {
    return `= ${state.value.results[id]}${step.value?.kind === "angle" ? "°" : " mm"}, used by name in later steps' expressions`;
  }
  if (made === "point" && state.value.points[id] !== undefined) return `at ${state.value.points[id]}`;
  return "";
});

/** What an expression came to in the preview, unless it is that number already. */
function worked(field: FieldSpec) {
  const result = step.value ? state.value?.stepValues[step.value.id]?.[field.key] : undefined;
  if (result === undefined || Number(value(field)) === Number(result)) return "";
  return result;
}

function set(field: string, value: unknown) {
  if (!step.value) return;
  send("set_step", { id: step.value.id, field, value });
}
</script>
