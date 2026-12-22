"""Which variable the cursor means, what range its Knob gets, and what the
source says afterwards - `joint_editor.knobs`.

The primary seam for the whole feature: everything decided here is decided
without a browser, a Worker or VS Code, which is what makes the rules
themselves - not the plumbing around them - the thing under test.
"""
from __future__ import annotations

import pytest

from joint_editor.knobs import CONTROLS
from joint_editor.knobs import Knob
from joint_editor.knobs import NumberControl
from joint_editor.knobs import find_knob
from joint_editor.knobs import range_diagnostics
from joint_editor.knobs import turn
from joint_editor.panel import Readout


def _control(source: str, line: int) -> NumberControl:
    knob = find_knob(source, line)
    assert knob is not None, f"no knob on line {line} of:\n{source}"
    assert isinstance(knob.control, NumberControl)
    return knob.control


# ---- which variable the cursor is on ------------------------------------------------------------


def test_the_cursor_finds_the_variable_on_its_own_line():
    source = "depth = 12.0\nwidth = 40.0\n"

    knob = find_knob(source, 2)

    assert knob is not None
    assert (knob.name, knob.value) == ("width", 40.0)


def test_a_line_with_no_assignment_on_it_has_no_knob():
    assert find_knob("depth = 12.0\n\nprint(depth)\n", 3) is None


def test_a_local_inside_a_function_is_as_bindable_as_a_module_constant():
    # The rewrite is textual and the Run that follows is a fresh one either
    # way, so nesting has no bearing on whether a value can be dragged.
    source = "def add_features(self):\n    depth = 12.0\n    return depth\n"

    knob = find_knob(source, 2)

    assert knob is not None
    assert knob.name == "depth"


def test_an_annotated_assignment_is_a_knob():
    knob = find_knob("depth: float = 12.0\n", 1)

    assert knob is not None
    assert knob.value == 12.0


def test_a_number_a_joint_keeps_on_itself_is_a_knob():
    # Where a joint's own constants actually live: set on `self` in
    # `__init__`, not standing alone at module level.
    source = "class J:\n    def __init__(self):\n        self.taper = 4.0\n"

    knob = find_knob(source, 3)

    assert knob is not None
    # Named as it is written, so the panel says what the line says.
    assert (knob.name, knob.value) == ("self.taper", 4.0)


def test_an_attribute_of_an_attribute_is_a_knob():
    source = "self.cut.depth = 2.0\n"

    knob = find_knob(source, 1)

    assert knob is not None
    assert knob.name == "self.cut.depth"


def test_an_annotated_attribute_is_a_knob():
    knob = find_knob("self.taper: float = 4.0\n", 1)

    assert knob is not None
    assert knob.name == "self.taper"


def test_turning_a_knob_on_an_attribute_rewrites_it_in_place():
    source = "class J:\n    def __init__(self):\n        self.taper = 4.0  # [0.0..12.0]\n"
    knob = find_knob(source, 3)

    rewritten, edit = turn(source, knob, 9.5)

    assert rewritten.splitlines()[2] == "        self.taper = 9.5  # [0.0..12.0]"
    # Indented, so the span has to be found rather than assumed.
    assert (edit.line, edit.start, edit.end) == (3, 21, 24)


def test_an_increment_is_a_knob_and_says_so():
    # The number is a literal on a line like any other, but it is not the
    # variable's value - so the label carries the operator rather than
    # claiming `self.setback` is 10.
    source = "self.setback += 10\n"

    knob = find_knob(source, 1)

    assert knob is not None
    assert (knob.name, knob.label, knob.value) == ("self.setback", "self.setback +=", 10)
    assert turn(source, knob, 17)[0] == "self.setback += 17\n"


def test_an_increment_nobody_sweeps_is_not_a_knob():
    # `<<=` takes a literal too. A range of bit shifts is not a thing anyone
    # drags, and a slider on one is noise where a Knob should be a signal.
    assert find_knob("flags <<= 2\n", 1) is None


def test_a_subscript_target_is_not_a_knob():
    # The key is an expression of its own, and one that is not a constant has
    # no stable identity to be the same Knob across two keystrokes.
    assert find_knob('params["depth"] = 4.0\n', 1) is None


def test_more_than_one_target_is_not_a_knob():
    # "the variable at the cursor" has no answer here, and a control for
    # something ambiguous is worse than no control.
    assert find_knob("depth = width = 12.0\n", 1) is None
    assert find_knob("depth, width = 12.0, 40.0\n", 1) is None


def test_a_value_that_is_not_a_literal_is_not_a_knob():
    # Nothing a control could write back into.
    assert find_knob("depth = compute_depth()\n", 1) is None
    assert find_knob("depth = width * 2\n", 1) is None


def test_source_that_does_not_parse_has_no_knobs():
    # The ordinary state of a buffer being typed into, not an error.
    assert find_knob("depth = 12.0\ndef broken(\n", 1) is None


def test_a_wrapped_value_is_found_on_the_line_its_literal_is_on():
    # The cursor is on the assignment; the edit belongs where the number is.
    knob = find_knob("depth = (\n    12.0\n)\n", 1)

    assert knob is not None
    assert knob.line == 2
    assert turn("depth = (\n    12.0\n)\n", knob, 6.0)[0] == "depth = (\n    6.0\n)\n"


def test_the_assignment_with_a_control_wins_when_a_line_holds_two():
    knob = find_knob('label = "cross"; depth = 12.0\n', 1)

    assert knob is not None
    assert knob.name == "depth"


# ---- which types get a control ------------------------------------------------------------------


def test_a_bool_is_not_a_number_to_drag():
    # `isinstance(True, int)` is the trap: a Toggle is the control this wants,
    # and a slider from 0 to 2 is what it would otherwise get.
    assert find_knob("flag = True\n", 1) is None


def test_types_with_no_control_yet_have_no_knob():
    assert find_knob('name = "cross_beam"\n', 1) is None
    assert find_knob("sizes = [1, 2, 3]\n", 1) is None


# ---- the range ----------------------------------------------------------------------------------


def test_a_derived_range_puts_the_value_in_the_middle_of_it():
    control = _control("depth = 12.0\n", 1)

    assert (control.minimum, control.maximum) == (0.0, 24.0)
    assert control.declared is False


def test_a_negative_value_derives_a_range_on_its_own_side_of_zero():
    control = _control("offset = -30.0\n", 1)

    assert (control.minimum, control.maximum) == (-60.0, 0.0)


def test_zero_gets_room_either_side_because_it_has_no_proportion():
    control = _control("offset = 0.0\n", 1)

    assert (control.minimum, control.maximum) == (-1.0, 1.0)


def test_a_comment_declares_the_range():
    control = _control("depth = 12.0  # [0..40]\n", 1)

    assert (control.minimum, control.maximum) == (0.0, 40.0)
    assert control.declared is True


def test_the_old_unbracketed_range_is_prose_now():
    # ADR-0021: the bracket is the declaration.
    assert _control("depth = 12.0  # 0..40\n", 1).declared is False


def test_a_declared_float_steps_by_its_most_precise_number():
    assert _control("t = 0.5  # [0.0..1.0]\n", 1).step == pytest.approx(0.1)
    assert _control("t = 0.25  # [0.0..1.0]\n", 1).step == pytest.approx(0.01)


def test_a_declared_int_steps_by_one():
    assert _control("count = 4  # [0..1000]\n", 1).step == 1.0


def test_a_declared_range_may_be_negative():
    control = _control("offset = -5.0  # [-30..30]\n", 1)

    assert (control.minimum, control.maximum) == (-30.0, 30.0)


def test_a_comment_that_is_not_a_range_is_just_a_comment():
    # Prose that happens to contain numbers is prose; a declaration has to be
    # the whole comment.
    control = _control("depth = 12.0  # see the drawing, 0..40 ish\n", 1)

    assert (control.minimum, control.maximum) == (0.0, 24.0)


def test_a_hash_inside_a_string_is_not_a_comment():
    # Tokenized rather than found with a regex, which is the difference
    # between a range and a string that reads like one.
    control = _control('depth = 12.0; label = "# [0..40]"\n', 1)

    assert control.declared is False


def test_a_backwards_range_is_ignored_rather_than_raising():
    # A typo in the developer's own file: the fallback is a working slider.
    control = _control("depth = 12.0  # [40..0]\n", 1)

    assert (control.minimum, control.maximum) == (0.0, 24.0)


def test_a_value_outside_its_declared_range_still_gets_the_declared_one():
    # The `Slider` clamps, and the first drag writes a value back inside it.
    control = _control("depth = 500.0  # [0..40]\n", 1)

    assert (control.minimum, control.maximum) == (0.0, 40.0)


# ---- writing the value back ---------------------------------------------------------------------


def test_turning_a_knob_replaces_the_literal_and_nothing_else():
    source = "width = 40.0\ndepth = 12.0  # [0..40]\n"
    knob = find_knob(source, 2)

    rewritten, edit = turn(source, knob, 30.0)

    assert rewritten == "width = 40.0\ndepth = 30.0  # [0..40]\n"
    assert (edit.line, edit.start, edit.end, edit.text) == (2, 8, 12, "30.0")


def test_an_int_variable_stays_an_int():
    # `spacing = 20` becoming `spacing = 20.3` changes the variable's type
    # behind the developer's back.
    source = "spacing = 20  # [0..60]\n"
    knob = find_knob(source, 1)

    rewritten, _ = turn(source, knob, 30.4)

    assert rewritten == "spacing = 30  # [0..60]\n"


def test_a_float_variable_never_loses_its_point():
    # `angle = 35.0` written back as `35` is the same type change the other
    # way round.
    source = "angle = 35.0  # [0..90]\n"
    knob = find_knob(source, 1)

    rewritten, _ = turn(source, knob, 30.0)

    assert rewritten == "angle = 30.0  # [0..90]\n"


def test_a_decimal_range_is_how_an_int_is_asked_to_become_fractional():
    source = "spacing = 20  # [0.0..60.0]\n"
    knob = find_knob(source, 1)

    rewritten, _ = turn(source, knob, 30.5)

    assert rewritten == "spacing = 30.5  # [0.0..60.0]\n"


def test_a_value_is_written_with_as_many_decimals_as_its_range_was():
    source = "depth = 12.00  # [0..40]\n"
    knob = find_knob(source, 1)

    assert turn(source, knob, 12.345)[0] == "depth = 12.35  # [0..40]\n"
    # Every tick of a drag, including one that lands on a round number.
    assert turn(source, knob, 30.0)[0] == "depth = 30.00  # [0..40]\n"


def test_a_derived_float_keeps_its_decimals_through_a_drag():
    source = "depth = 12.0\n"
    knob = find_knob(source, 1)

    assert turn(source, knob, 12.34)[0] == "depth = 12.3\n"
    assert turn(source, knob, 20.0)[0] == "depth = 20.0\n"


def test_a_value_beyond_the_range_is_written_at_the_range():
    source = "depth = 12.0  # [0..40]\n"
    knob = find_knob(source, 1)

    assert turn(source, knob, 500.0)[0] == "depth = 40.0  # [0..40]\n"


def test_an_edit_counts_columns_as_vs_code_does():
    # An emoji is one Python character and two UTF-16 code units, and VS Code
    # counts the latter. The Python rewrite and the VS Code edit must agree.
    source = 'label = "\U0001f9f1"; depth = 12.0\n'
    knob = find_knob(source, 1)

    rewritten, edit = turn(source, knob, 20.0)

    assert rewritten == 'label = "\U0001f9f1"; depth = 20.0\n'
    assert (edit.start, edit.end) == (knob.start + 1, knob.end + 1)


def test_windows_line_endings_survive_a_turn():
    source = "width = 40.0\r\ndepth = 12.0\r\n"
    knob = find_knob(source, 2)

    assert turn(source, knob, 6.0)[0] == "width = 40.0\r\ndepth = 6.0\r\n"


def test_a_non_ascii_character_earlier_in_the_line_does_not_shift_the_edit():
    # `ast` reports UTF-8 byte offsets; every consumer of these counts
    # characters, and an umlaut in the variable's own name - which Python
    # allows and this project's users write - is enough to tell them apart.
    source = "höhe = 12.0\n"
    knob = find_knob(source, 1)

    rewritten, edit = turn(source, knob, 6.0)

    assert rewritten == "höhe = 6.0\n"
    assert (edit.start, edit.end) == (7, 11)


def test_turning_a_knob_that_no_longer_fits_its_source_is_an_error():
    # A caller holding a Knob from a buffer three edits ago: better a
    # traceback than a literal written into the middle of another statement.
    stale = Knob(
        name="depth", label="depth", line=9, start=8, end=12, value=12.0,
        control=_control("depth = 12.0\n", 1),
    )

    with pytest.raises(ValueError, match="points at line"):
        turn("depth = 12.0\n", stale, 6.0)


# ---- holding a range still under a drag ---------------------------------------------------------


def test_a_derived_range_is_held_while_the_cursor_stays_on_the_variable():
    # The bug this exists for: a range recomputed from the value the slider
    # is producing halves every time the thumb passes the middle, and the
    # thumb chases it.
    before = find_knob("depth = 12.0\n", 1)

    after = find_knob("depth = 6.0\n", 1, previous=before)

    assert after.control is before.control
    assert after.value == 6.0


def test_a_held_range_is_dropped_once_the_value_leaves_it():
    # Typed in by hand, not dragged: a slider pinned to its own maximum while
    # the source says 500 is a control lying about the code it drives.
    before = find_knob("depth = 12.0\n", 1)

    after = find_knob("depth = 500.0\n", 1, previous=before)

    assert (after.control.minimum, after.control.maximum) == (0.0, 1000.0)


def test_moving_to_another_variable_gets_that_variable_s_own_range():
    before = find_knob("depth = 12.0\nwidth = 40.0\n", 1)

    after = find_knob("depth = 12.0\nwidth = 40.0\n", 2, previous=before)

    assert (after.control.minimum, after.control.maximum) == (0.0, 80.0)


def test_a_declared_range_is_re_read_rather_than_held():
    # Editing the comment is how a developer changes the range, so it has to
    # take effect on the next keystroke.
    before = find_knob("depth = 12.0  # [0..40]\n", 1)

    after = find_knob("depth = 12.0  # [0..100]\n", 1, previous=before)

    assert after.control.maximum == 100.0


def test_the_shape_survives_a_turn_so_the_control_is_not_rebuilt():
    # What `EditorPanel.show_knob` compares. If a turn changed it, every tick
    # of a drag would replace the slider being dragged.
    source = "depth = 12.0\n"
    knob = find_knob(source, 1)

    rewritten, _ = turn(source, knob, 6.0)

    assert find_knob(rewritten, 1, previous=knob).shape == knob.shape


# ---- the registry ------------------------------------------------------------------------------


def test_every_kind_can_update_the_element_it_built():
    # `element` and `update` are a pair - the second is what keeps a control
    # from being rebuilt underneath the drag turning it - and a kind that
    # implements one without the other fails here rather than in a browser.
    for control in CONTROLS:
        claimed = control.claim(1.0, None)
        assert claimed is not None, control
        element = claimed.element("knob", "depth", 1.0, lambda value: None)
        claimed.update(element, 1.5)
        assert element.props()["value"] == 1.5


def test_a_control_refuses_an_element_it_did_not_build():
    control = _control("depth = 12.0\n", 1)

    with pytest.raises(TypeError):
        control.update(Readout("knob", "depth"), 6.0)


# ---- what is wrong with a range comment ---------------------------------------------------------


NOT_A_NUMBER = "A range needs a number assigned on its line, such as depth = 12.0  # [0..40]."


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("depth = 12.0  # [40..0]\n", "[40..0] runs backwards: put the smaller number first."),
        ("depth = 500.0  # [0..40]\n", "500.0 is outside [0..40]."),
        ("depth = 12.0  # [0..]\n", "Expected a range such as # [0..20] or # [0.0..1.0]."),
        ("depth = width * 2  # [0..40]\n", NOT_A_NUMBER),
        ("flag = True  # [0..1]\n", NOT_A_NUMBER),
    ],
)
def test_a_range_comment_that_cannot_be_used_says_why(source, message):
    assert range_diagnostics(source) == [(1, message)]


@pytest.mark.parametrize(
    "source",
    [
        "depth = 12.0  # [0..40]\n",
        "class J:\n    def __init__(self):\n        self.taper = 4.0  # [0.0..12.0]\n",
        "depth = 12.0  # see the drawing, [0..40] ish\n",
        "# [1, 2, 3]\n",
        "depth = 12.0  # [0..40\n(",
    ],
)
def test_a_good_range_prose_and_broken_source_say_nothing(source):
    assert range_diagnostics(source) == []


def test_a_zero_parameter_is_ranged_on_the_joint_s_scale_where_it_is_known():
    # A setback of 0 mm on 120 mm beams: a slider of ±1 mm would move nothing.
    control = NumberControl.claim(0.0, None, zero_reach=120.0)
    assert (control.minimum, control.maximum) == (-120.0, 120.0)
    plain = NumberControl.claim(0.0, None)
    assert (plain.minimum, plain.maximum) == (-1.0, 1.0)
