# Joint Editor

A VS Code extension for developing new `compas_timber` joints. Its core value is a live loop: edit Python, see the resulting beam geometry immediately. The output is source code — a module a developer drops into an installable package.

## Authoring

**Joint Module**:
A complete, self-contained Python module defining one `Joint` subclass and any helpers it needs. The unit of authorship and the tool's only output artifact.
_Avoid_: script, snippet, joint definition, joint file

**Fixture**:
The complete non-code input to a Run: the beams and their cross-sections, the Role Bindings, and the values of the joint's remaining parameters. Declarative and serializable — never Python. Bound to one class rather than to a module, since a Joint Module may define several. Saved alongside its Joint Module as that module's test fixture when the situation is the developer's own; otherwise a **Stock Fixture** stands in (ADR-0015). One file can hold several, named, which differ only in their beams; the joint is tried on all of them and drawn on one (ADR-0019).
_Avoid_: scene, setup, test case, model, assembly, parameter set

**Stock Fixture**:
A Fixture shipped with the tool, several per topology (L, T, X), which any Joint Module of that topology is tried on; the first is the one a module with no Fixture of its own opens on. Read-only: duplicating one makes it the module's own. They are chosen by the class's `SUPPORTED_TOPOLOGY`, with its Role Bindings always guessed. What lets opening a module be the whole setup.
_Avoid_: default scenario, default fixture, sample

**Preset**:
One of the wider set of beam situations only Trials run on - sharper angles, slopes, a rolled beam, other sections - made from a topology's square Stock Fixture by a line of a table rather than written out (ADR-0025). Not on the strip, and not saved anywhere.

**Trial**:
One Run in the Trials grid: a Fixture or Preset, with the joint as it is or one parameter at its low or high. Run on request, never at a keystroke; green means it ran, not that the joint is right (ADR-0025).
_Avoid_: test, validation, check (the strip's Fixtures are checked at every keystroke)

**Starter**:
A (Joint Module, Fixture) pair a new joint begins life as — the two cannot be shipped separately, since a module's `SUPPORTED_TOPOLOGY` has to agree with the beams it is run against. One per topology. For a topology with a Stock Fixture this pairing is no longer what makes the first Run work, only what gives the module a test fixture of its own.
_Avoid_: template, boilerplate, scaffold, example

**Role Binding**:
The mapping from a Fixture's beams to the named element parameters of the class under edit (`main_beam`, `cross_beam`, `beam_a`…). Guessed by introspecting `__init__`, and freely overridable, because most joints carry no type information to guess from. Swapping a Role Binding is a first-class edit, not a change to any beam's geometry.
_Avoid_: beam order, assignment, argument mapping

**Timeline**:
The steps a Joint Module was generated from, kept in its Fixture file as `timeline` and edited in the viewport instead of in the code (ADR-0024). It is not an input to a Run, which only sees the module it wrote. The beams it is shown on are the **Fixture**'s, as for any other module (ADR-0023). Open only while the code is still what those steps generate; **locked** once somebody has written in it, until they go back: with the numbers they changed, or without what they wrote (ADR-0020, ADR-0022).
_Avoid_: history, recipe, graph, wizard

**No-code mode**, **Expert mode**:
The two ways to work on a Joint Module, chosen in the viewport. No-code shows the Timeline and its panels; expert shows the code, with the Knob, the Probe and the Panel. The module is the same file in both, and a hand-written one only has expert (ADR-0022).
_Avoid_: beginner mode, code mode, view

**Step**:
One entry of a Timeline: a plane, a measurement, a cut, a lap. Runs in order, may name what earlier ones made, and becomes a few lines of the module.
_Avoid_: feature, operation, node, command

## Running

**Run**:
One evaluation of a Joint Module against a Fixture, producing per-beam geometry, Drawables, and errors. A Run is a pure function of (source, Fixture) — it carries nothing from previous Runs.
_Avoid_: execution, evaluation, compile

**Worker**:
The OS process that performs Runs. Warm (its imports are already paid for), disposable, and holds no session state, so it can be killed and respawned at any time without loss.
_Avoid_: kernel, session, sandbox, interpreter

**Environment**:
The Python environment a Worker runs in, and so which `compas_timber` a Run uses. **Managed** - built by the extension from a lockfile it ships, pinned to a known `compas_timber` - unless the developer opts into a **Custom** one of their own, typically holding an editable `compas_timber`. Always shown, never inferred (ADR-0016).
_Avoid_: venv, interpreter, runtime, installation

**Sweep**:
Dragging a single Fixture parameter — the angle between beams, the orientation of the whole assembly — and watching the Runs update live, to judge by eye whether the joint behaves sensibly across the range. A way of looking, never a pass or a fail.
_Avoid_: batch, range test, parameter study, validation

## Viewing

**Drawable**:
Any geometry a Run emits for the viewport: final beam geometry, blanks, indexed `ref_sides`, cutting planes, subtraction volumes, centerlines, and the geometry carried on errors. All are COMPAS types already covered by `compas_pb`; Breps are tessellated to meshes before they cross the wire.
_Avoid_: visual, layer, overlay, preview

**Debug Mark**:
Something a Joint Module says about itself from inside `add_features()`, through an importable package whose calls are no-ops outside a Worker. Either a **Debug Draw** (a Drawable — a bisector plane, a candidate frame) which reaches the viewport, or a **Debug Value** (a number or index the developer wants to watch) which reaches the strip beneath the Sweep slider. Identified by label; a label emitted twice in one Run is a sequence, and a label missing from a Run means its branch wasn't taken. Asked for in the module's own source, and so still there when the developer looks elsewhere — unlike a **Probe**, which the cursor asks for and the cursor takes away.
_Avoid_: debug geometry, trace, log

**Panel**:
The tool's own UI inside the viewport — the elements drawn over the viewer's canvas, as opposed to anything the viewer supplies itself. Declared in Python and rendered by our overlay (ADR-0012); every element is identified by an id and carries a label, so a Panel is a list of named things rather than a layout.
_Avoid_: HUD, widget, toolbar, controls

**Knob**:
The control the Panel offers for one value in the Joint Module, chosen by that value's Python type — a number gets a slider. The cursor picks which variable has one; dragging it rewrites that value's literal in the buffer, so the file is always what the viewport is showing. Only a literal gets one, since only a literal can be written back — a variable the cursor lands on whose value the source cannot state gets a **Probe** instead. Distinct from a **Role Binding**, which maps beams to parameters and involves no UI.
_Avoid_: binding, widget, handle, parameter, slider

**Probe**:
The other thing the cursor can pick out: a variable whose value the source cannot state, watched by the Run rather than controlled. Standing on `face = self.cross_beam.ref_sides[facing_index]` draws that frame in the viewport; standing on a variable holding a number reports it in the Panel. Read, never dragged, and it writes nothing — which is what distinguishes it from a **Knob**, the outcome the same cursor gets when the value *is* a literal. Distinct from a **Debug Mark**, which the Joint Module asks for in its own source and which outlives looking away.
_Avoid_: watch, inspect, hover, evaluate

**Live** / **Stale**:
A per-beam property of what the viewport is showing. Live means the geometry came from the most recent Run, even if errors are attached to it. Stale means that Run produced no geometry for that beam and an earlier Run's geometry is standing in — always rendered ghosted.
_Avoid_: last good, cached, frozen, fallback

**Drift**:
A disagreement between a joint's `__init__` signature and its numpydoc `Parameters` block — a parameter present in one and missing from the other. Reported as a diagnostic, since it is a defect in the Joint Module rather than in the tool.
_Avoid_: mismatch, doc error
