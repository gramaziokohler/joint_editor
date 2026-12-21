"""The timeline and the Fixture sets, from the design in a file to what the bridge answers (ADR-0019, ADR-0020)."""

from __future__ import annotations

import copy
import json
import time

import pytest

from joint_editor import fixture_file
from joint_editor import server
from joint_editor.cli import main
from joint_editor.fixture import Fixture
from joint_editor.run import run
from joint_editor.server import Bridge
from joint_editor.situation import arrange
from joint_editor.situation import situation
from joint_editor.stock import choose_fixture
from joint_editor.stock import fixtures_for
from joint_editor.stock import stock_fixtures
from joint_editor.timeline.codegen import ORIGIN
from joint_editor.timeline.codegen import generate
from joint_editor.timeline.design import new_step
from joint_editor.timeline.edits import EditError
from joint_editor.timeline.session import TimelineSession
from joint_editor.timeline.source import FORMER_ORIGIN
from joint_editor.timeline.source import carried
from joint_editor.timeline.source import design_in
from joint_editor.timeline.source import untouched
from joint_editor.timeline.templates import TEMPLATES
from joint_editor.timeline.view import view

PATH = "joint.py"


def _design(template="t_butt"):
    return TEMPLATES[template][2]()


def _source(template="t_butt"):
    return generate(_design(template)).source


# --- Fixture sets ------------------------------------------------------------


@pytest.mark.parametrize("topology", ["TOPO_T", "TOPO_L", "TOPO_X"])
def test_every_stock_topology_comes_with_several_fixtures(topology):
    assert len(stock_fixtures(topology)) >= 5


@pytest.mark.parametrize(("angle", "slope"), [(90, 0), (60, 0), (45, 30)])
def test_beams_are_put_at_the_angle_and_slope_they_are_asked_for(angle, slope):
    beams = arrange(stock_fixtures("TOPO_T")[0].fixture.beams, angle=angle, slope=slope)

    meeting = situation(beams)
    assert (meeting.angle, meeting.slope) == (pytest.approx(angle), pytest.approx(slope))


def test_own_fixtures_come_before_the_stock_ones_and_keep_the_rest_of_the_file(tmp_path):
    path = tmp_path / "joint.fixture.json"
    beams = stock_fixtures("TOPO_T")[0].fixture.beams
    fixture_file.add_fixture(path, "Roof", beams)
    data = json.loads(path.read_text())
    path.write_text(json.dumps({**data, "params": {"gap": 3}}))

    assert fixture_file.add_fixture(path, "Roof", beams) == "Roof 2"
    fixture_file.rename_fixture(path, "Roof 2", "Floor")

    offered = fixtures_for(_source(), path)
    assert [one.name for one in offered[:2]] == ["Roof", "Floor"]
    assert offered[0].fixture.params == {"gap": 3}
    assert not offered[2].own


def test_a_file_of_fixtures_only_is_a_fixture_by_its_first(tmp_path):
    path = tmp_path / "joint.fixture.json"
    fixture_file.add_fixture(path, "Roof", stock_fixtures("TOPO_T")[0].fixture.beams)

    assert len(Fixture.from_json(path).beams) == 2


def test_removing_the_last_fixture_removes_the_file(tmp_path):
    path = tmp_path / "joint.fixture.json"
    fixture_file.add_fixture(path, "Roof", stock_fixtures("TOPO_T")[0].fixture.beams)

    fixture_file.remove_fixture(path, "Roof")

    assert not path.exists()


# --- A file that generates and reads back -------------------------------------


@pytest.mark.parametrize("template", TEMPLATES)
def test_a_template_reads_back_untouched_and_runs(template):
    source = _source(template)
    design = _design(template)

    assert untouched(source, design)
    topology = design["topology"]
    result = run(source, stock_fixtures(f"TOPO_{topology}")[0].fixture, filename=PATH)
    assert result.load_failure is None
    # A finding about this one template, not about the timeline: see ADR-0020.
    if template != "pegged_tenon":
        assert all(step["status"] == "ok" for step in _statuses(design, topology))


def _statuses(design, topology):
    shown = view(design, stock_fixtures(f"TOPO_{topology}")[0].fixture, None)
    return [{"status": status} for status in shown.state["status"].values()]


def test_reformatting_is_not_a_hand_edit_but_a_comment_is():
    source, design = _source(), _design()

    assert untouched(source.replace("\n\n\n", "\n\n"), design)
    assert not untouched(source + "# mine\n", design)


def _with_design(source, design):
    """`source` as it was written before ADR-0024: with its design at the end."""
    comment = "# The design this file was generated from: the Joint Editor shows it as a timeline."
    return f"{source.replace(ORIGIN, FORMER_ORIGIN)}\n\n{comment}\nJOINT_DESIGN = {design!r}\n"


def _with_drawn_beams(design, *beams):
    """The module of `design` as it was written before ADR-0023: with its beams, as (start, end), in its design."""
    source, design = generate(design).source, copy.deepcopy(design)
    for beam, (start, end) in zip(design["beams"], beams, strict=True):
        beam.update(start=start, end=end, width=80, height=160, normal=[0, 0, 1])
    return _with_design(source, {**design, "version": 1})


DRAWN_T = ([0, 900, 0], [0, 0, 0]), ([-600, 0, 0], [600, 0, 0])


def test_the_design_is_not_in_the_module_and_one_that_has_it_still_is_a_timeline():
    source = _source()
    assert "JOINT_DESIGN" not in source

    older = _with_drawn_beams(_design(), *DRAWN_T)
    design = design_in(older)
    assert design["beams"][0]["start"] == [0, 900, 0]
    assert untouched(older, design)
    assert not untouched(older.replace("def add_features", "def add_feature"), design)
    assert generate(design).source == source


def test_a_file_from_before_the_beams_had_types_still_is_a_timeline():
    source = _source()
    older = _with_design(source, _design())
    older = older.replace("from compas_timber.elements import Beam\n", "").replace(" -> Beam:", ":")
    older = older.replace(" -> list[Beam]:", ":")
    assert "-> " not in older[: older.index("JOINT_DESIGN = ")]
    design = design_in(older)

    assert untouched(older, design)
    assert carried(older.replace("def add_features", "def add_feature"), design) is None
    assert not untouched(older.replace("def add_features(self):", "def add_features(self) -> None:"), design)


def test_a_new_joint_on_the_timeline_is_untouched_with_its_steps_beside_it(tmp_path, capsys):
    path = tmp_path / "corner_joint.py"

    assert main(["new", str(path), "--timeline", "l_miter"]) == 0

    source = path.read_text(encoding="utf-8")
    fixture_path = tmp_path / "corner_joint.fixture.json"
    design = fixture_file.read_timeline(fixture_path)
    assert design["name"] == "CornerJoint"
    assert untouched(source, design)
    assert capsys.readouterr().out.splitlines() == [str(path), str(fixture_path)]
    assert main(["params", str(path), str(fixture_path)]) == 0

    # Neither is written over, and neither is written without the other.
    path.unlink()
    assert main(["new", str(path), "--timeline", "l_miter"]) == 1
    assert not path.exists()


def test_a_file_with_only_a_timeline_leaves_the_beams_to_the_stock_fixtures(tmp_path):
    path = tmp_path / "joint.fixture.json"
    fixture_file.set_timeline(path, _design())

    assert not any(one.own for one in fixtures_for(_source(), path))
    assert choose_fixture(_source(), path).fixture == stock_fixtures("TOPO_T")[0].fixture


def test_changing_the_fixtures_keeps_the_timeline(tmp_path):
    path = tmp_path / "joint.fixture.json"
    beams = stock_fixtures("TOPO_T")[0].fixture.beams
    fixture_file.set_timeline(path, _design())

    fixture_file.add_fixture(path, "Roof", beams)
    fixture_file.remove_fixture(path, "Roof")
    assert fixture_file.only_timeline(path)
    fixture_file.set_fixture(path, Fixture(beams=beams, params={"gap": 3}))

    assert fixture_file.own_fixtures(path)[0].fixture.params == {"gap": 3}
    assert fixture_file.read_timeline(path) == _design()


# --- Numbers changed by hand, carried back (ADR-0022) -----------------------------


def _by_hand(source, *changes):
    """`source` with its code changed."""
    for old, new in changes:
        assert old in source
        source = source.replace(old, new)
    return source


def test_numbers_changed_by_hand_are_carried_into_the_design():
    source = _by_hand(_source("notched_t_butt"), ("mill_depth=20", "mill_depth=35.5"))

    design = carried(source, _design("notched_t_butt"))

    assert design["parameters"][0]["expression"] == "35.5"
    assert "mill_depth=35.5" in generate(design).source


def test_several_numbers_are_carried_at_once_and_a_negative_one_too():
    design = _design()
    design["parameters"] = [
        {"name": name, "expression": value, "kind": "length", "exposed": True, "description": "", "min": "", "max": ""}
        for name, value in (("one", "5"), ("two", "5"), ("three", "-7"))
    ]
    source = _by_hand(generate(design).source, ("two=5", "two=-6"), ("three=-7", "three=8"))

    after = carried(source, design)

    assert [one["expression"] for one in after["parameters"]] == ["5", "-6", "8"]


@pytest.mark.parametrize(
    "change",
    [
        ("def add_features(self):", "def add_features(self):\n        extra = 1"),
        ("mill_depth=20", "mill_depth=20 + 1"),
        ("# ---- Joinery", "# mine\n    # ---- Joinery"),
        ("class ", "clas "),
    ],
)
def test_anything_but_a_number_stays_code(change):
    source = _by_hand(_source("notched_t_butt"), change)

    assert carried(source, _design("notched_t_butt")) is None


def test_a_number_outside_its_parameters_range_stays_code():
    design = _design("notched_t_butt")
    design["parameters"][0].update(min="5", max="40")
    source = _by_hand(generate(design).source, ("mill_depth=20", "mill_depth=90"))

    assert carried(source, design) is None


# --- The beam a new step is for ---------------------------------------------------


# Steps that need a field picked before they work on a T: main_beam ends short of the joint's
# point, where a drilling starts out, and the other two do the same with no beam chosen.
UNFINISHED = {
    ("drilling", "main_beam"),
    ("slot", "main_beam"),
    ("double_cut", "main_beam"),
    ("double_cut", "cross_beam"),
}


@pytest.mark.parametrize("beam", ["main_beam", "cross_beam"])
@pytest.mark.parametrize("kind", ["extend", "cut", "double_cut", "lap", "pocket", "slot", "drilling", "tenon"])
def test_a_step_works_on_the_chosen_beam(kind, beam):
    design = _design()
    design["steps"] = []

    step = new_step(kind, design, beam=beam)
    design["steps"].append(step)

    assert step["fields"]["beam"] == beam
    if (kind, beam) in UNFINISHED:
        return
    shown = view(design, stock_fixtures("TOPO_T")[0].fixture, None)
    assert shown.state["errors"] == {}


def test_a_beam_is_not_cut_with_its_own_plane():
    design = _design()
    design["steps"] += [new_step("plane", design)]  # on cross_beam
    design["steps"] += [new_step("move", design)]  # and one from that

    assert new_step("cut", design, beam="main_beam")["fields"]["plane"].startswith("@")
    assert new_step("cut", design, beam="cross_beam")["fields"]["plane"] == "main_beam.ref"


# --- The session ---------------------------------------------------------------


def _session(source=None, design=None):
    session = TimelineSession()
    session.follow(PATH, source or _source(), design or _design())
    return session


def _edit(session, action, **data):
    """An action in the panels, with the text and the design it makes kept as the bridge does."""
    source = session.edit(action, data)
    session.follow(PATH, source, session.design)
    return source


def test_a_module_that_never_had_a_timeline_is_code():
    session = TimelineSession()
    session.follow(PATH, "x = 1\n", None)

    assert session.mode == "code"


def test_a_hand_edit_locks_the_timeline_and_taking_it_back_unlocks_it():
    session = _session()

    session.follow(PATH, _source() + "# mine\n", _design())
    assert session.mode == "locked"
    assert session.edit("add_step", {"kind": "plane"}) is None

    session.follow(PATH, _source(), _design())
    assert session.active


def test_an_undo_in_the_editor_takes_the_design_back_with_it():
    session = _session()
    before, first = session.design, _source()
    after = _edit(session, "add_step", kind="plane")
    stored = session.design

    assert session.follow(PATH, first, stored)
    assert session.active
    assert session.design == before
    # And its redo, or the edit itself, where a message from before it came in late.
    assert session.follow(PATH, after, before)
    assert session.design == stored


def test_a_design_put_in_the_fixture_file_by_somebody_else_is_not_written_over():
    session = _session()
    other = _design()
    other["steps"].pop()

    assert not session.follow(PATH, _source(), other)
    assert session.mode == "locked"
    assert session.edit("back_to_timeline", {"drop": True}) == generate(other).source


def test_going_back_to_the_timeline_drops_the_hand_edits():
    session = _session(_source() + "# mine\n")

    assert session.edit("back_to_timeline", {"drop": True}) == _source()


def test_a_syntax_error_mid_keystroke_keeps_the_design_to_go_back_to():
    session = _session()

    session.follow(PATH, _source().replace("class ", "clas "), _design())

    assert session.mode == "locked"
    assert session.edit("back_to_timeline", {"drop": True}) == _source()


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("set_design", {"field": "name", "value": "not a name"}),
        ("set_design", {"field": "roles", "value": ["main beam", "cross_beam"]}),
        ("set_parameter", {"index": 0, "field": "name", "value": "class"}),
    ],
)
def test_an_edit_that_would_break_the_file_is_refused(action, data):
    session = _session(_source("tenon_mortise"), _design("tenon_mortise"))

    with pytest.raises(EditError, match="can't be a name"):
        session.edit(action, data)

    assert session.design == _design("tenon_mortise")


@pytest.mark.parametrize("value", ["", "main_beam.", "1 +", ")", "'", "import os"])
def test_a_half_typed_expression_leaves_a_timeline_that_can_be_mended(value):
    session = _session(_source("tenon_mortise"), _design("tenon_mortise"))

    _edit(session, "set_parameter", index=0, field="expression", value=value)

    assert session.active


def test_a_slider_drag_is_one_step_to_undo():
    session = _session(_source("tenon_mortise"), _design("tenon_mortise"))
    for value in ("41", "42", "43"):
        _edit(session, "set_parameter", index=0, field="expression", value=value, merge="parameter 0")

    assert session.edit("undo", {}) == _source("tenon_mortise")


def test_expert_mode_is_the_code_and_going_back_takes_its_numbers_along():
    before = _source("notched_t_butt")
    session = _session(before, _design("notched_t_butt"))
    session.edit("expert", {})
    assert not session.active
    assert session.edit("add_step", {"kind": "plane"}) is None

    session.follow(PATH, _by_hand(before, ("mill_depth=20", "mill_depth=35")), session.design)
    _edit(session, "back_to_timeline")

    assert session.active
    assert session.design["parameters"][0]["expression"] == "35"
    assert session.edit("undo", {}) == before


def test_looking_at_the_code_and_going_back_leaves_the_file_alone():
    session = _session()

    session.edit("expert", {})

    assert session.edit("back_to_timeline", {}) is None
    assert session.active


def test_expert_mode_is_one_modules_own():
    session = _session()
    session.edit("expert", {})

    session.follow("other.py", _source(), _design())
    assert session.active
    session.follow(PATH, _source(), _design())
    assert not session.active


# --- The bridge ------------------------------------------------------------------


class _Viewport:
    def __init__(self):
        self.pushed, self.marks = [], ()

    def push(self, result):
        self.pushed.append(result)

    def show_timeline(self, marks):
        self.marks = marks

    def beam_index(self, guid):
        return {"main": 0, "cross": 1}.get(guid)

    def forget_beams(self):
        pass

    def show(self, **_):
        pass

    def hide_ref_sides(self):
        pass

    show_ref_sides = hide_ref_sides

    def color_by_role(self, on):
        self.by_role = on

    def point_at(self, geometry):
        self.pointed_at = geometry


class _Wire:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def last(self, event):
        return next((one for one in reversed(self.sent) if one["event"] == event), None)


class _Editor:
    """A module on its timeline, with a real Worker behind the bridge, and an editor that applies what it is sent."""

    def __init__(self, bridge, folder):
        self.bridge, self.folder, self.wire = bridge, folder, bridge._wire
        self.path = folder / "joint.py"
        self.fixture_path = folder / "joint.fixture.json"
        self.open(_design())

    def open(self, design):
        self.source = generate(design).source
        fixture_file.set_timeline(self.fixture_path, design)

    @property
    def design(self):
        return fixture_file.read_timeline(self.fixture_path)

    def run(self):
        return self.bridge.handle_run(
            {
                "module_path": str(self.path),
                "module_source": self.source,
                "fixture_path": str(self.fixture_path),
                "fuse_seconds": 0,
            }
        )

    def act(self, action, **data):
        self.wire.sent.clear()
        answer = self.bridge.handle_timeline({"action": action, "data": data})
        rewrite = self.wire.last("rewrite")
        if rewrite:
            self.source = rewrite["source"]
        return answer

    @property
    def state(self):
        message = self.wire.last("timeline")
        return message and message["state"]

    def until(self, settled):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.state and settled(self.state):
                return self.state
            time.sleep(0.02)
        pytest.fail(f"never came: {self.state}")


@pytest.fixture
def editor(monkeypatch, tmp_path):
    monkeypatch.setattr(server.Viewport, "connect", lambda **_: _Viewport())
    bridge = Bridge(_Wire(), host="", port=0)
    yield _Editor(bridge, tmp_path)
    bridge.close()


def _checked(state):
    return all(one["status"] != "pending" for one in state["fixtures"]["list"])


def test_a_timeline_is_drawn_and_tried_on_every_fixture(editor):
    assert editor.run()["pushed"]

    state = editor.until(_checked)
    assert state["mode"] == "timeline"
    assert set(state["view"]["status"].values()) == {"ok"}
    assert [one["status"] for one in state["fixtures"]["list"]] == ["ok"] * 5
    assert editor.bridge._viewport.by_role


def test_an_edit_in_the_panels_rewrites_the_file_into_a_timeline_again(editor):
    editor.run()

    answer = editor.act("add_step", kind="plane")

    assert answer["notice"] is None
    design = editor.design
    assert untouched(editor.source, design)
    assert len(design["steps"]) == len(_design()["steps"]) + 1
    assert editor.wire.last("highlight")["lines"] is not None


def test_an_undo_in_the_editor_puts_the_earlier_steps_back_in_the_fixture_file(editor):
    editor.run()
    before = editor.source
    editor.act("add_step", kind="plane")
    assert editor.design != _design()

    editor.source = before
    editor.run()

    assert editor.state["mode"] == "timeline"
    assert editor.design == _design()


def test_an_edit_the_code_does_not_show_is_kept_and_run(editor):
    editor.run()

    editor.act("set_marker", index=1)

    assert editor.wire.last("rewrite") is None
    assert editor.design["marker"] == 1
    assert editor.until(lambda state: state["design"]["marker"] == 1 and state["view"])


def test_a_broken_fixture_file_is_reported_and_left_alone(editor):
    editor.fixture_path.write_text("{")

    assert "fixture" in editor.run()["diagnostics"][0]["message"]
    editor.act("add_step", kind="plane")

    assert editor.fixture_path.read_text() == "{"
    assert editor.source == _source()


def test_moving_to_another_fixture_leaves_the_file_alone(editor):
    editor.run()
    other = editor.until(_checked)["fixtures"]["list"][1]["id"]

    editor.act("fixture", id=other)

    state = editor.until(lambda state: state["fixtures"]["chosen"] == other)
    assert state["fixtures"]["form"]["angle"] == pytest.approx(60)
    assert editor.wire.last("rewrite") is None
    assert fixture_file.only_timeline(editor.fixture_path)


def test_a_stock_fixture_is_duplicated_to_be_changed(editor):
    editor.run()

    assert "duplicate" in editor.act("fixture_set", field="angle", value=70)["notice"]

    editor.act("fixture_copy")
    editor.until(lambda state: (state["fixtures"]["chosen"] or "").startswith("own:"))
    editor.act("fixture_set", field="angle", value=70)
    state = editor.until(lambda state: state["fixtures"]["form"]["angle"] == pytest.approx(70))
    editor.act("fixture_set", field="width", value=90, index=1)
    state = editor.until(lambda state: state["fixtures"]["form"]["beams"][1]["width"] == 90)
    assert state["fixtures"]["form"]["angle"] == pytest.approx(70)


def test_hand_edited_code_still_runs_with_the_timeline_locked(editor):
    editor.source += "# mine\n"

    assert editor.run()["pushed"]

    assert editor.state["mode"] == "locked"
    assert editor.state["design"] is None
    assert not editor.bridge._viewport.by_role
    assert editor.until(_checked)

    assert "no-code mode" in editor.act("back_to_timeline")["notice"]
    assert editor.source.endswith("# mine\n")

    editor.act("back_to_timeline", drop=True)
    assert editor.source == _source()


def test_an_action_the_design_does_not_allow_says_why(editor):
    editor.run()

    answer = editor.act("set_design", field="topology", value="Q")

    assert "topology" in answer["notice"]
    assert editor.source == _source()


def test_a_joint_of_three_beams_is_drawn_on_its_own(editor):
    # No topology of three beams has a Stock Fixture: it gets those of two, and a mirror of the first beam.
    editor.run()
    editor.act("add_beam")

    state = editor.until(lambda state: state["design"] and len(state["design"]["roles"]) == 3 and _checked(state))

    assert [one["status"] for one in state["fixtures"]["list"]] == ["ok"] * 5
    assert editor.run()["pushed"]
    assert editor.state["mode"] == "timeline"
    assert _third_beam(editor) == ([500, 0, 0], [500, -600, 0])
    assert fixture_file.only_timeline(editor.fixture_path)

    # Code of its own does not take the third beam away.
    editor.source += "# mine\n"
    assert editor.run()["pushed"]
    assert editor.state["mode"] == "locked"
    assert len(editor.bridge._viewport.pushed[-1].beams) == 3


def _third_beam(editor):
    line = editor.bridge._current.beams[2].centerline
    return list(line.start), list(line.end)


def test_a_beam_added_goes_into_the_modules_own_fixtures_and_undo_brings_a_removed_one_back(editor):
    path = editor.folder / "joint.fixture.json"
    fixture_file.add_fixture(path, "Roof", stock_fixtures("TOPO_T")[0].fixture.beams)

    def own():
        return fixture_file.own_fixtures(path)[0].fixture.beams

    editor.run()
    editor.act("add_beam")
    assert len(own()) == 3
    fixture_file.set_beams(path, "Roof", (*own()[:2], own()[0]))
    placed = own()

    editor.act("remove_beam", index=1)
    assert own() == (placed[0], placed[2])
    editor.act("undo")
    assert own() == placed
    editor.act("undo")
    assert own() == placed[:2]


def test_the_beams_of_an_older_file_move_to_its_fixture_file_with_the_first_edit(editor):
    path = editor.fixture_path
    path.unlink()
    editor.source = _with_drawn_beams(_design(), *DRAWN_T)
    editor.run()
    assert editor.state["mode"] == "timeline"
    editor.act("fixture", id="stock:As drawn")
    assert not path.exists()

    editor.act("add_step", kind="plane")

    assert "JOINT_DESIGN" not in editor.source
    assert editor.design["beams"] == [{"faces": "cross_beam"}, {"faces": "main_beam"}]
    (drawn,) = fixture_file.own_fixtures(path)
    assert [(list(b.centerline.start), list(b.centerline.end)) for b in drawn.fixture.beams] == [*DRAWN_T]
    assert editor.run()["pushed"]
    assert editor.state["fixtures"]["chosen"] == "own:As drawn"

    # Undone in the editor, the text has them again: they are the same ones, not two more.
    editor.source = _with_drawn_beams(_design(), *DRAWN_T)
    editor.run()
    assert [one["name"] for one in editor.state["fixtures"]["list"]].count("As drawn") == 1
    editor.act("add_step", kind="plane")
    assert len(fixture_file.own_fixtures(path)) == 1


def test_an_older_file_of_three_beams_is_drawn_on_them(editor):
    editor.run()
    editor.act("add_beam")
    third = ([0, 0, 0], [0, -700, 300])
    editor.source = _with_drawn_beams(editor.design, *DRAWN_T, third)
    editor.fixture_path.unlink()

    assert editor.run()["pushed"]
    assert editor.state["fixtures"]["chosen"] == "stock:As drawn"
    assert _third_beam(editor) == third


def test_expert_mode_is_the_codes_and_its_numbers_come_back(editor):
    editor.open(_design("notched_t_butt"))
    editor.run()

    editor.act("expert")
    assert editor.wire.last("show_code")["path"] == str(editor.path)
    assert editor.until(lambda state: state["expert"])["design"] is None

    editor.source = _by_hand(editor.source, ("mill_depth=20", "mill_depth=35"))
    editor.run()
    assert editor.state["mode"] == "locked"
    assert editor.act("back_to_timeline")["notice"] is None

    assert "mill_depth=35" in editor.source
    assert untouched(editor.source, editor.design)
    assert editor.until(lambda state: state["design"])["design"]["parameters"][0]["expression"] == "35"


def test_a_step_added_goes_on_the_beam_clicked_in_the_view(editor):
    editor.run()

    editor.act("beam", guid="cross")
    assert editor.state["beam"] == "cross_beam"
    editor.act("beam", guid="not a beam")
    assert editor.state["beam"] == "cross_beam"
    editor.act("beam", guid=None)
    assert editor.state["beam"] is None
