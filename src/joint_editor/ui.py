"""The Joint Editor's own panel.

Which elements the viewport shows, and what each one says.

`joint_editor.panel` is the mechanism - element types, state, interactions,
routes. This is the one panel this project builds out of it, and the place
every addition goes - the toggle for the indexed `ref_sides`, a Debug Value
strip one day. Keeping the two apart is what makes those additions
Python-only edits in one file rather than changes to a transport.

The bridge owns one of these for its lifetime and tells it two things: about
each Run it pushed, and about where the cursor is. Pushes rather than Runs on
purpose - a Run withheld by the ghosting fuse changed nothing on screen, and
a panel that announced it would be describing geometry nobody is looking at.

The elements differ in kind, and `show_knob` is where that shows: the
geometry readout is added once and lives as long as the bridge, while the
Knob (`joint_editor.knobs`, docs/knobs.md) comes and goes with the cursor and
must survive being dragged while it does. The Probe readout
(`joint_editor.probes`, ADR-0014) comes and goes with the cursor too, but has
nothing to survive - it is replaced outright by every Run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from joint_editor.environment import MISSING
from joint_editor.environment import UNPACKAGED
from joint_editor.knobs import NumberControl
from joint_editor.panel import Button
from joint_editor.panel import Choice
from joint_editor.panel import Panel
from joint_editor.panel import Readout
from joint_editor.panel import Slider
from joint_editor.panel import Toggle
from joint_editor.probes import PROBE_LIMIT
from joint_editor.result import ANALYSES
from joint_editor.viewport import RENDER_MODES

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

    from joint_editor.environment import Origin
    from joint_editor.knobs import Knob
    from joint_editor.panel import Element
    from joint_editor.probes import Probe
    from joint_editor.result import JointParam
    from joint_editor.result import ProbeObservation
    from joint_editor.result import RunResult
    from joint_editor.stock import FixtureChoice

# The elements this panel can hold, named because tests and any future
# caller should reach them by the same names the renderer echoes back.
GEOMETRY = "geometry"
ENVIRONMENT = "environment"
FIXTURE = "fixture"
KNOB = "knob"
PROBE = "probe"
REF_SIDES = "ref_sides"
FEATURES = "features"
RENDER = "render"
ANALYSIS = "analysis"
# The groups, and where each is drawn. The ways of looking - labels, ref
# sides, features, render mode, analysis - are the toolbar; what holds for
# the session is the status bar; the joint's own parameters and whatever the
# cursor is on are the card.
STATUS = "status"
DISPLAY = "display"
PARAMS = "params"
CURSOR = "cursor"
LABELS = "labels"
ANALYSIS_OFF = "off"
# One element per joint parameter, under this prefix and the parameter's name.
PARAM = "param:"
SAVE_PARAMS = "save_params"
# What an agent drew (ADR-0018), and the button that takes it away.
AGENT = "agent"
CLEAR_AGENT = "clear_agent"


def _describe(result: RunResult) -> tuple[str, str]:
    """What the geometry readout says about a Run, as (value, tone).

    Live and Stale are the domain's own words (CONTEXT.md), so this uses them
    rather than inventing a third vocabulary for the same state. Separated
    from the panel itself because this - and not the plumbing - is the part
    with a rule in it.
    """
    beams = len(result.beams)
    if beams == 0:
        return "no geometry", "muted"

    live = sum(1 for beam in result.beams if beam.live)
    stale = beams - live
    if stale == 0:
        return f"{beams} beam{'' if beams == 1 else 's'} live", "ok"
    if live == 0:
        # Every beam ghosted: the fuse has burned through and what is on
        # screen is entirely from an older Run. A worse state than "some of
        # this is out of date", and the tone vocabulary exists to say so.
        return f"{stale} stale", "bad"
    return f"{live} live · {stale} stale", "warn"


def _observed(observations: Sequence[ProbeObservation]) -> tuple[str, str]:
    """What the Probe readout says about what a Run saw, as (value, tone).

    Three outcomes, and the middle one is the reason this exists rather than
    the readout simply showing a `repr`:

    - **Nothing.** The line did not run this Run - a branch not taken, or a
      Probe pointing into source the buffer has since moved. Said in words,
      because an empty readout and a variable holding an empty value look
      identical otherwise.
    - **One value.** Its `repr`, and the tone says whether it also reached
      the viewport: geometry is drawn, a number is only ever read here.
    - **Several.** A probed line inside a loop, reported as a sequence in
      call order like a twice-emitted Debug Mark label. The count leads,
      since "this ran nine times" is usually the surprise.
    """
    if not observations:
        return "not reached this Run", "warn"

    tone = "ok" if observations[0].drawable else "muted"
    if len(observations) == 1:
        return observations[0].value, tone

    count = f"{PROBE_LIMIT}+" if len(observations) >= PROBE_LIMIT else str(len(observations))
    return f"{count} values \u00b7 {observations[0].value}", tone


class EditorPanel(Panel):
    """The panel the bridge installs on its viewport.

    A `Panel` subclass rather than a wrapper around one, so it can be handed
    straight to `Viewport.connect` - there is nothing about it the transport
    needs to know.
    """

    def __init__(
        self,
        on_ref_sides: Callable[[bool], None] | None = None,
        on_features: Callable[[bool], None] | None = None,
        on_render_mode: Callable[[str], None] | None = None,
        on_param: Callable[[str, Any], None] | None = None,
        on_analysis: Callable[[str | None], None] | None = None,
        on_labels: Callable[[bool], None] | None = None,
        on_save_params: Callable[[], None] | None = None,
        on_clear_agent: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.add_group(STATUS, "status")
        self.add_group(DISPLAY, "toolbar")
        self.add_group(PARAMS, "card", "Parameters")
        self.add_group(CURSOR, "card", "At cursor")
        self.add_group(AGENT, "card", "Agent")
        # Which `compas_timber` the Runs import (ADR-0016). In the status
        # bar, because it holds for the whole session rather than for one Run.
        self._environment = self.add(
            Readout(ENVIRONMENT, "compas_timber", value="checking", tone="muted", icon="package", mono="label"), STATUS
        )
        # What the beams are: the module's own Fixture, or a Stock Fixture
        # standing in for one (ADR-0015). Said, because the two look alike
        # in the viewport and only one of them is a file you can edit.
        self._fixture = self.add(
            Readout(FIXTURE, "Fixture", value="waiting for a Run", tone="muted", icon="file", mono="value"), STATUS
        )
        # The indexed ref-side frames: what you need while picking a side,
        # and in the way of the joint the rest of the time.
        self.add(Toggle(LABELS, "Beam roles", value=True, on_change=on_labels, icon="beam-roles"), DISPLAY)
        self.add(Toggle(REF_SIDES, "Reference sides", value=True, on_change=on_ref_sides, icon="ref-sides"), DISPLAY)
        # How the beams are drawn - ways of looking, so like the ref sides
        # they change the picture and never the Run. Off, Features shows each
        # beam's blank: what the joint started from, extensions included.
        self.add(Toggle(FEATURES, "Features", value=True, on_change=on_features, icon="features"), DISPLAY)
        self.add(Choice(RENDER, "Render", RENDER_MODES, on_change=on_render_mode), DISPLAY)
        # compas_timber's geometry utilities, drawn for every pair of beams:
        # what a joint asks of its beams to pick a side or a direction,
        # shown rather than computed in your head (`joint_editor.analysis`).
        self.add(
            Choice(
                ANALYSIS,
                "Analysis",
                (ANALYSIS_OFF, *ANALYSES),
                on_change=lambda name: on_analysis(None if name == ANALYSIS_OFF else name) if on_analysis else None,
            ),
            DISPLAY,
        )
        # Whether what you are looking at is Live or Stale - a per-beam
        # property the viewport shows by ghosting but never states.
        self._geometry = self.add(Readout(GEOMETRY, "Geometry", value="waiting for a Run", tone="muted"), STATUS)
        # The Knob, when the cursor is on a variable that has one. Unlike
        # every other element here it comes and goes, so what it is *now* has
        # to be remembered to know whether the next one replaces it.
        self._knob: Knob | None = None
        # The Probe, when the cursor is on a variable no literal can
        # describe. Comes and goes the same way, and for the same reason has
        # to be remembered.
        self._probe: Probe | None = None
        # The joint's own parameters, each with the control driving it, kept
        # so a Run reporting the value a drag just set updates the slider
        # being dragged rather than replacing it. Like the Knob, a derived
        # range is held while the value stays inside it.
        self._params: dict[str, tuple[NumberControl | None, Element]] = {}
        self._on_param = on_param
        self._on_save_params = on_save_params
        self._on_clear_agent = on_clear_agent

    def show_params(
        self, params: Sequence[JointParam], *, unsaved: int = 0, zero_reach: float | None = None
    ) -> None:
        """Offer a control for each of the joint's parameters, and a way to keep what was dragged.

        A number gets a slider, ranged as a Knob's is (docs/knobs.md); a bool
        a checkbox. Dragging one re-runs with that value, held in the bridge,
        not the Fixture - `unsaved` is how many such values there are, and
        while there are any a button writes them into the Fixture. A zero
        gets `zero_reach` either side: the joint's scale, which a zero has none of.
        """
        with self._lock:
            names = set()
            for param in params:
                names.add(param.name)
                self._show_param(param, zero_reach)
            for name in [n for n in self._params if n not in names]:
                self.remove(PARAM + name)
                del self._params[name]

            if unsaved and SAVE_PARAMS not in self:
                self.add(Button(SAVE_PARAMS, "Save parameters to Fixture", on_press=self._on_save_params), PARAMS)
            elif not unsaved and SAVE_PARAMS in self:
                self.remove(SAVE_PARAMS)

    def show_agent_marks(self, count: int) -> None:
        """Say how many marks agents have drawn, with a button to clear them, while there are any."""
        with self._lock:
            if CLEAR_AGENT in self:
                self.remove(CLEAR_AGENT)
            if count:
                label = f"Clear {count} agent drawing{'s' if count != 1 else ''}"
                self.add(Button(CLEAR_AGENT, label, on_press=self._on_clear_agent), AGENT)

    def _show_param(self, param: JointParam, zero_reach: float | None = None) -> None:
        """Update `param`'s control in place, or give it a new one. Callers hold the lock."""
        name, value = param.name, param.value
        control, element = self._params.get(name, (None, None))
        if isinstance(value, bool):
            if isinstance(element, Toggle):
                element.set(value)
                return
            control, element = None, Toggle(PARAM + name, name, value=value, on_change=self._param_handler(name))
        else:
            # A value dragged to either end re-centres the range on itself, so
            # a parameter starting at 0 (a reach of 1) can be dragged out to
            # wherever it needs to be, a release at a time.
            # Reshaped in place rather than replaced, so it keeps its place in
            # the panel and its node under the pointer.
            if control is not None and isinstance(element, Slider):
                if not control.fits(value) or value in (control.minimum, control.maximum):
                    control = NumberControl.claim(value, None, zero_reach=zero_reach) or control
                    element.reshape(control.minimum, control.maximum, control.step)
                    self._params[name] = (control, element)
                control.update(element, value)
                return
            control = NumberControl.claim(value, None, zero_reach=zero_reach)
            assert control is not None  # noqa: S101 - a non-bool number is always claimed
            handler = self._param_handler(name, integral=control.integral)
            element = control.element(PARAM + name, name, value, handler)

        if name in self._params:
            self.remove(PARAM + name)
        self._params[name] = (control, element)
        self.add(element, PARAMS)

    def _param_handler(self, name: str, *, integral: bool = False) -> Callable[[Any], None]:
        """What a drag of `name`'s control calls: the bridge's handler, with an int kept an int."""

        def changed(value: Any) -> None:
            if self._on_param is not None:
                self._on_param(name, round(value) if integral else value)

        return changed

    def show_run(self, result: RunResult) -> None:
        """Report a Run that reached the viewport."""
        value, tone = _describe(result)
        self._geometry.set(value, tone)

    def show_environment(self, origin: Origin) -> None:
        """Say which `compas_timber` the Runs import.

        Quiet when it is an ordinary install of any kind, since that is the
        normal state and the readout is there to be glanced at. Not when
        there is no package behind it, or none at all: then the version a
        Run used is something nobody can say.
        """
        tone = "warn" if origin.kind in (MISSING, UNPACKAGED) else "muted"
        self._environment.set(origin.summary, tone)

    def show_fixture(self, choice: FixtureChoice) -> None:
        """Say which Fixture the Runs are using, or that there is none."""
        self._fixture.set(choice.label, "warn" if choice.fixture is None else "muted")

    def show_knob(self, knob: Knob | None, on_change: Callable[[Any], None]) -> None:
        """Offer a control for the variable the cursor is on, or take the last one away.

        Taken away when the cursor moved somewhere without one.

        Three cases, and the middle one is the whole point: the same variable
        with a new value *updates* the existing element rather than replacing
        it, because a control rebuilt underneath a drag loses the drag. The
        Knob's `shape` is what "the same" means - it excludes the value, which
        changes on every tick of one.

        Under the panel's lock, so a swap is one version to a poll rather than
        two with an empty panel in between.
        """
        with self._lock:
            if knob is None:
                if self._knob is not None:
                    self.remove(KNOB)
                    self._knob = None
                    self._show_cursor_line()
                return

            if self._knob is not None and self._knob.shape == knob.shape:
                knob.control.update(self[KNOB], knob.value)
                self._knob = knob
                self._show_cursor_line()
                return

            if self._knob is not None:
                self.remove(KNOB)
            self._knob = knob
            self.add(knob.element(KNOB, on_change), CURSOR)
            self._show_cursor_line()

    def show_probe(self, probe: Probe | None, observations: Sequence[ProbeObservation] | None = None) -> None:
        """Report what the cursor's variable held, or take the last report away.

        Called twice per Probe and the two calls differ: once when the
        cursor arrives, before any Run has looked, and again when the Run
        that observes it comes back. The first is what makes the readout
        appear at once rather than a Run later - a variable the developer is
        looking at should be acknowledged before it is answered.

        Which is why `observations` is `None` rather than empty for the
        first of those. An empty sequence is a Run that looked and saw
        nothing, which is a real finding about the code - a branch not taken
        - and must not read as a Run that has not happened yet.

        Unlike `show_knob` there is nothing to preserve across a replacement:
        a Probe is read, never dragged, so a new value can simply be set on
        the element that is already there.
        """
        with self._lock:
            if probe is None:
                if self._probe is not None:
                    self.remove(PROBE)
                    self._probe = None
                    self._show_cursor_line()
                return

            value, tone = ("waiting for a Run", "muted") if observations is None else _observed(observations)
            if self._probe is not None and self._probe.name == probe.name:
                readout = self[PROBE]
                assert isinstance(readout, Readout)  # noqa: S101 - PROBE is only ever a Readout
                readout.set(value, tone)
                self._probe = probe
                self._show_cursor_line()
                return

            if self._probe is not None:
                self.remove(PROBE)
            self._probe = probe
            self.add(Readout(PROBE, probe.name, value=value, tone=tone, mono="label"), CURSOR)
            self._show_cursor_line()

    def _show_cursor_line(self) -> None:
        """Head the cursor's section with the line the Knob or Probe is on. Callers hold the lock."""
        held = self._knob or self._probe
        self.set_detail(CURSOR, None if held is None else f"line {held.line}")
