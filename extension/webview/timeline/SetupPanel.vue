<template>
  <div v-if="state" class="jd-panel">
    <p v-if="state.error" class="jd-error" role="alert">{{ state.error }}</p>
    <label class="jd-field">
      <span>Class name</span>
      <TextField :model-value="design.name" mono title="The joint's class: a Python name, e.g. NotchedTButtJoint" @commit="setDesign('name', $event)" />
    </label>
    <label class="jd-field">
      <span>Description</span>
      <textarea class="jd-input" rows="2" :value="design.description" placeholder="What the joint does, for its docstring" @change="setDesign('description', ($event.target as HTMLTextAreaElement).value)" />
    </label>
    <label class="jd-field">
      <span>Topology</span>
      <select :value="design.topology" @change="setDesign('topology', ($event.target as HTMLSelectElement).value)">
        <option v-for="(label, key) in topologies" :key="key" :value="key">{{ label }}</option>
      </select>
    </label>
    <p v-if="state.topologyWarning" class="jd-warning" role="status">
      <TriangleAlert class="size-4" /> {{ state.topologyWarning }}
    </p>

    <div v-for="(beam, index) in design.beams" :key="index" class="jd-beam" :style="{ borderColor: color(index) }">
      <div class="jd-row">
        <span class="jd-swatch" :style="{ background: color(index) }" />
        <TextField class="jd-grow" :model-value="design.roles[index]" mono title="The beam's role: a Python name, the joint's argument" @commit="setRole(index, $event)" />
        <button v-if="design.beams.length > 2" class="jd-icon-button jd-danger" :title="`Remove ${design.roles[index]}`" @click="send('remove_beam', { index })">
          <X class="size-4" />
        </button>
      </div>
      <label class="jd-field">
        <span>Reference side faces</span>
        <select :value="beam.faces" title="Its reference side is the long side facing this beam" @change="setDesign('faces', [index, ($event.target as HTMLSelectElement).value])">
          <option v-for="role in design.roles.filter((r) => r !== design.roles[index])" :key="role" :value="role">{{ role }}</option>
        </select>
      </label>
    </div>
    <button class="jd-add-button jd-add-beam" title="Add a beam: it starts as a mirror of the first beam, from the other side of the joint" @click="send('add_beam')">
      <Plus class="size-4" /> Add a beam
    </button>
    <p class="jd-hint">The beams themselves are the Fixture's, below. Moving one in the view only helps to look: the joint stays as it is.</p>
  </div>
</template>

<script setup lang="ts">
import { Plus, TriangleAlert, X } from "lucide-vue-next";
import { computed } from "vue";

import { BEAM_COLORS, designer, send, type Design } from "./state";
import TextField from "./TextField.vue";

const state = computed(() => designer.state);
const design = computed(() => state.value?.design as Design);

/** The topologies for this many beams: L, T, X for two, Y and K for more. */
const topologies = computed(() => {
  const vocabulary = state.value?.vocabulary;
  if (!vocabulary) return {};
  const two = design.value.beams.length === 2;
  const keys = vocabulary.order.topologies.filter((key) => ["L", "T", "X"].includes(key) === two || key === design.value.topology);
  return Object.fromEntries(keys.map((key) => [key, vocabulary.topologies[key]]));
});

function color(index: number) {
  return BEAM_COLORS[index % BEAM_COLORS.length];
}

function setDesign(field: string, value: unknown) {
  send("set_design", { field, value });
}

function setRole(index: number, value: string) {
  const roles = [...design.value.roles];
  roles[index] = value;
  setDesign("roles", roles);
}

</script>
