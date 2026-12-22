/** What the panels show, and how they talk to the bridge (`joint_editor.server`). */
import { reactive } from "vue";

/** A field of a kind of step, as Python's STEP_KINDS. */
export interface FieldSpec {
  key: string;
  label: string;
  type: "name" | "role" | "side" | "plane" | "point" | "pivot" | "place" | "direction" | "axis" | "expression" | "bool" | "choice" | "tag" | "roles";
  /** The group the field is shown in: "Apply on", "Where", "Size", ... */
  section: string;
  unit: string;
  help: string;
  /** For a choice: [value, label] */
  options: [string, string][];
}

export interface StepKind {
  label: string;
  help: string;
  /** "geometry", "measure", "beams" or "processing" */
  category: string;
  /** What the step makes for later steps: "plane", "point", "number", or null */
  makes: string | null;
  fields: FieldSpec[];
}

export interface Step {
  id: string;
  kind: string;
  label: string;
  condition: string;
  suppressed: boolean;
  fields: Record<string, string | boolean | string[]>;
}

export interface Parameter {
  name: string;
  expression: string;
  kind: string;
  exposed: boolean;
  description: string;
  /** Its range, for the slider and the joint's check: a number, or "" for none */
  min: string;
  max: string;
}

/** A measured distance, drawn as a dimension: its ends in viewer units. */
export interface Dimension {
  id: string;
  a: number[];
  b: number[];
  text: string;
  selected: boolean;
}

export interface Design {
  version: number;
  name: string;
  description: string;
  topology: string;
  roles: string[];
  /** For each role, the role of the beam its reference side faces */
  beams: { faces: string }[];
  parameters: Parameter[];
  steps: Step[];
  marker: number | null;
}

/** "ok", "error", "inactive" (its condition was false), "not_reached" (after an error), "skipped" */
export type Status = "ok" | "error" | "inactive" | "not_reached" | "skipped";

/** One of the Fixtures the joint is tried against (ADR-0019). */
export interface FixtureRow {
  id: string;
  name: string;
  /** In the module's own Fixture file, and so one that can be changed */
  own: boolean;
  status: "ok" | "error" | "pending";
  message: string | null;
}

/** The Fixture the joint is drawn on, as its form shows it. */
export interface FixtureForm {
  id: string;
  name: string;
  own: boolean;
  /** How its first two beams meet, in degrees; none if they don't */
  angle: number | null;
  slope: number | null;
  beams: { role: string; width: number; height: number }[];
}

/** One trial: a Fixture at one column, and how the joint came out there (ADR-0025). */
export interface TrialCell {
  status: "ok" | "error";
  message: string | null;
}

/** The joint run on every Fixture and preset, at each parameter's low and high (ADR-0025). */
export interface Trials {
  /** "stale": the code changed since they ran, so what is there is of other code */
  status: "idle" | "running" | "done" | "stale" | "stopped";
  done: number;
  total: number;
  rows: { id: string; name: string; kind: "own" | "stock" | "preset" }[];
  /** The joint as it is first, then one parameter moved at a time */
  columns: { id: string; label: string }[];
  /** row id -> column id -> how it came out */
  cells: Record<string, Record<string, TrialCell>>;
  /** The trial drawn in the view instead of a Fixture of the strip: [row id, column id] */
  viewing: [string, string] | null;
}

/** What the bridge sends after each Run and each action (`timeline` in joint_editor.server). */
export interface BridgeState {
  /** A timeline, one changed by hand since, or code that never had one (ADR-0020) */
  mode: "timeline" | "locked" | "code";
  /** Put in expert mode: worked on as code, timeline or not (ADR-0022) */
  expert: boolean;
  module: string | null;
  design: Design | null;
  selected: string | null;
  /** The role of the beam clicked in the view: the one a new step is for */
  beam: string | null;
  canUndo: boolean;
  canRedo: boolean;
  view: Omit<DesignerState, "design" | "selected" | "beam" | "canUndo" | "canRedo"> | null;
  fixtures: { list: FixtureRow[]; chosen: string | null; form: FixtureForm | null };
  trials: Trials;
}

/** What the timeline's panels draw: the design, and what it came to on the Fixture. */
export interface DesignerState {
  design: Design;
  selected: string | null;
  beam: string | null;
  canUndo: boolean;
  canRedo: boolean;
  status: Record<string, Status>;
  errors: Record<string, string>;
  values: Record<string, string>;
  /** The worked-out value of each expression field of each step: step id -> field -> value */
  stepValues: Record<string, Record<string, string>>;
  /** What the measure steps came to: step id -> value */
  results: Record<string, string>;
  /** Where the point steps are: step id -> "x, y, z" */
  points: Record<string, string>;
  error: string | null;
  topology: string | null;
  topologyWarning: string | null;
  /** What each step uses by name: parameters, measurements, earlier planes and points */
  uses: Record<string, string[]>;
  /** What each step's reference fields may name: [value, label, type] */
  references: Record<string, [string, string, string][]>;
  /** The measured distances, as dimensions in the view (none while their layer is hidden) */
  dimensions: Dimension[];
  /** The selected step's BTLx processings: their values, as a carpenter reads them */
  machining: { beam: string; kind: string; values: [string, string][] }[];
  vocabulary: {
    stepKinds: Record<string, StepKind>;
    parameterKinds: Record<string, string>;
    sides: Record<string, string>;
    categories: Record<string, { label: string; help: string }>;
    /** The order of the dicts' keys, which the trip from Python doesn't keep */
    order: { categories: string[]; stepKinds: string[]; topologies: string[]; sides: string[] };
    topologies: Record<string, string>;
    measurements: Record<string, string>;
    functions: Record<string, string>;
  };
}

/** A field being picked in the view (see picking.ts). */
export interface Picking {
  stepId: string;
  field: string;
  /** The field's type: plane, point, ..., or "side" (a long side of `beam`) */
  type: string;
  beam?: string;
  /** What is under the pointer, as Python names it */
  label: string;
}

/** Everything as the bridge last sent it, and what only this page knows. */
export const designer = reactive<{
  bridge: BridgeState | null;
  /** The timeline's half of it, while the module is one */
  state: DesignerState | null;
  /** Counts the states received: fields put back Python's value after each one. */
  version: number;
  /** The field being picked in the view, if one is */
  picking: Picking | null;
  /** Why the last action was not done, in words */
  notice: string | null;
  /** The `jointEditor.expertMode` setting: whether the No-code / Expert switch is offered */
  expertMode: boolean;
}>({ bridge: null, state: null, version: 0, picking: null, notice: null, expertMode: false });

/** Takes a state from the bridge, or forgets the last one. */
export function receive(next: BridgeState | null): void {
  designer.bridge = next;
  const { design = null, view = null } = next ?? {};
  designer.state =
    next && design && view
      ? { ...view, design, selected: next.selected, beam: next.beam, canUndo: next.canUndo, canRedo: next.canRedo }
      : null;
  designer.version += 1;
}

/** The colours of the beams in the view, by role (as Python's display.BEAM_COLORS). */
export const BEAM_COLORS = ["#e1bc6a", "#8fb8de", "#9fcf8a", "#d9a0c8", "#c9a37e", "#8fd0c9"];

export function roleColor(role: string): string {
  const index = designer.state?.design.roles.indexOf(role) ?? -1;
  return index < 0 ? "#999" : BEAM_COLORS[index % BEAM_COLORS.length];
}

/** Highlights a beam's side or a plane (as a plane field's value) in the view; null clears it. */
export function hover(ref: string | null): void {
  void send("hover", { ref });
}

/** The page's line to the bridge (viewer.ts); absent where the viewport is in a browser. */
interface Host {
  request(cmd: string, body: unknown): Promise<unknown>;
}
interface Answer {
  notice: string | null;
  pick: { ref: string | null; label: string } | null;
}

/** Actions nobody pressed a button for: they neither raise a notice nor clear one. */
const QUIET = new Set(["ready", "hover", "pick_hover", "beam"]);

/** Sends an action to the bridge; what it changes comes back as a state. */
export async function send(action: string, data?: unknown): Promise<Answer | null> {
  const host = (window as { jointEditorHost?: Host }).jointEditorHost;
  if (!host) return null;
  try {
    const answer = (await host.request("timeline", { action, data: data ?? {} })) as Answer;
    if (!QUIET.has(action)) designer.notice = answer.notice;
    return answer;
  } catch (error) {
    if (!QUIET.has(action)) designer.notice = error instanceof Error ? error.message : String(error);
    return null;
  }
}

/** The selected step, if any. */
export function selectedStep(): Step | null {
  const state = designer.state;
  if (!state?.selected) return null;
  return state.design.steps.find((step) => step.id === state.selected) ?? null;
}
