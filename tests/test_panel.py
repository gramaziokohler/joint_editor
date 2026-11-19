"""The panel mechanism: what the renderer is told, what an interaction does,
and the two rules the whole thing rests on - `version` changes exactly when
something changed, and an element's state is never seen half-applied.

The renderer itself is not tested here (it is a browser, and the PRD's "not
automated in v1" covers it); what is tested is the contract it is written
against.
"""
from __future__ import annotations

import threading

import pytest
from fastapi import HTTPException

from joint_editor import frontend
from joint_editor import panel as panel_module
from joint_editor.panel import SLOTS
from joint_editor.panel import Button
from joint_editor.panel import Choice
from joint_editor.panel import Element
from joint_editor.panel import Panel
from joint_editor.panel import Readout
from joint_editor.panel import Slider
from joint_editor.panel import Toggle


def test_an_element_describes_itself_with_its_type_id_and_label():
    panel = Panel()
    panel.add(Readout("geometry", "Geometry", value="3 beams live", tone="ok"))

    (element,) = panel.state()["elements"]

    assert element == {
        "type": "readout",
        "id": "geometry",
        "label": "Geometry",
        "value": "3 beams live",
        "tone": "ok",
    }


def test_elements_are_rendered_in_the_order_they_were_added():
    panel = Panel()
    panel.add(Readout("a", "A"))
    panel.add(Button("b", "B"))
    panel.add(Toggle("c", "C"))

    assert [e["id"] for e in panel.state()["elements"]] == ["a", "b", "c"]


def test_a_duplicate_id_is_refused():
    # Ids are how the renderer addresses an element back; two of them would
    # make an interaction ambiguous.
    panel = Panel()
    panel.add(Readout("geometry", "Geometry"))

    with pytest.raises(ValueError, match="duplicate element id"):
        panel.add(Toggle("geometry", "Something else"))


def test_an_element_belongs_to_one_panel():
    element = Readout("geometry", "Geometry")
    Panel().add(element)

    with pytest.raises(ValueError, match="already in a panel"):
        Panel().add(element)


def test_an_element_can_be_removed_again():
    # A Knob follows the cursor onto a variable and off it again, so the
    # panel has to hold something that comes and goes.
    panel = Panel()
    panel.add(Readout("geometry", "Geometry"))
    panel.add(Slider("knob", "depth", min=0, max=10))

    panel.remove("knob")

    assert [e["id"] for e in panel.state()["elements"]] == ["geometry"]


def test_removing_an_element_changes_the_version():
    panel = Panel()
    panel.add(Readout("geometry", "Geometry"))
    before = panel.version

    panel.remove("geometry")

    assert panel.version != before


def test_removing_an_element_that_is_not_there_is_an_error():
    # Same reason an interaction for an unknown id is: it means this list
    # and whatever tracks it have drifted apart.
    with pytest.raises(KeyError):
        Panel().remove("knob")


def test_a_removed_element_is_released_rather_than_left_pointing_at_the_panel():
    panel = Panel()
    element = panel.add(Readout("geometry", "Geometry"))

    panel.remove("geometry")
    version = panel.version
    element.set("something else")

    assert panel.version == version


# ---- version --------------------------------------------------------------------------------
#
# The renderer re-renders only when `version` changes, so every rule about
# when it moves is a rule about whether a change reaches the screen at all -
# or whether an untouched control gets rebuilt under someone's cursor.


def test_adding_an_element_changes_the_version():
    panel = Panel()
    before = panel.version

    panel.add(Readout("geometry", "Geometry"))

    assert panel.version != before


def test_setting_a_new_value_changes_the_version():
    panel = Panel()
    readout = panel.add(Readout("geometry", "Geometry", value="waiting for a Run"))
    before = panel.version

    readout.set("3 beams live", "ok")

    assert panel.version != before


def test_setting_the_value_it_already_has_does_not_change_the_version():
    panel = Panel()
    readout = panel.add(Readout("geometry", "Geometry", value="3 beams live", tone="ok"))
    before = panel.version

    readout.set("3 beams live", "ok")

    assert panel.version == before


def test_an_element_configured_before_it_is_added_does_not_need_a_panel():
    readout = Readout("geometry", "Geometry")

    readout.set("3 beams live", "ok")

    assert Panel().add(readout).props() == {"value": "3 beams live", "tone": "ok"}


# ---- readout --------------------------------------------------------------------------------


def test_a_readout_keeps_its_tone_when_only_the_text_is_set():
    readout = Readout("geometry", "Geometry", value="3 live · 1 stale", tone="warn")

    readout.set("2 live · 2 stale")

    assert readout.tone == "warn"


def test_an_unknown_tone_is_refused():
    # A tone is a name the stylesheet has a rule for; a typo would render as
    # no tone at all, silently.
    with pytest.raises(ValueError, match="unknown tone"):
        Readout("geometry", "Geometry").set("anything", "chartreuse")


def test_a_readout_ignores_an_interaction():
    # Output only. The renderer never posts one, but a stale renderer might.
    readout = Readout("geometry", "Geometry", value="3 beams live")

    readout.handle("nonsense")

    assert readout.value == "3 beams live"


# ---- interactions ---------------------------------------------------------------------------


def test_an_interaction_runs_the_element_handler():
    seen = []
    panel = Panel()
    panel.add(Toggle("ref_sides", "Ref sides", value=False, on_change=seen.append))

    panel.handle("ref_sides", True)

    assert seen == [True]


def test_re_posting_the_value_an_element_already_has_runs_nothing():
    seen = []
    panel = Panel()
    panel.add(Toggle("ref_sides", "Ref sides", value=True, on_change=seen.append))
    before = panel.version

    panel.handle("ref_sides", True)

    assert seen == []
    assert panel.version == before


def test_setting_a_toggle_from_python_does_not_run_its_handler():
    # The handler is what an interaction means; code that just set the value
    # already knows it did.
    seen = []
    toggle = Panel().add(Toggle("ref_sides", "Ref sides", value=False, on_change=seen.append))

    toggle.set(True)

    assert seen == []
    assert toggle.value is True


def test_an_interaction_with_an_unknown_id_is_an_error():
    # It means the renderer and this list have drifted apart, which is worth
    # surfacing rather than swallowing.
    with pytest.raises(KeyError):
        Panel().handle("no-such-element", True)


def test_pressing_a_button_runs_its_handler():
    pressed = []
    panel = Panel()
    panel.add(Button("frame", "Frame view", on_press=lambda: pressed.append(True)))

    panel.handle("frame", None)

    assert pressed == [True]


def test_a_button_press_leaves_the_version_alone():
    # A Button has no state, so nothing on screen changed - anything it wants
    # to say back it says by changing some other element.
    panel = Panel()
    panel.add(Button("frame", "Frame view"))
    before = panel.version

    panel.handle("frame", None)

    assert panel.version == before


# ---- slider ---------------------------------------------------------------------------------


def test_a_slider_reports_its_range_to_the_renderer():
    panel = Panel()
    panel.add(Slider("angle", "Angle", min=0.0, max=90.0, step=1.0, value=45.0))

    (element,) = panel.state()["elements"]

    assert element["min"] == 0.0
    assert element["max"] == 90.0
    assert element["step"] == 1.0
    assert element["value"] == 45.0


def test_a_slider_starts_at_its_minimum_when_given_no_value():
    assert Slider("angle", "Angle", min=10.0, max=90.0).value == 10.0


def test_a_slider_needs_a_range():
    with pytest.raises(ValueError, match="needs max > min"):
        Slider("angle", "Angle", min=90.0, max=90.0)


def test_an_out_of_range_value_is_clamped_rather_than_passed_to_the_handler():
    # A handler receiving a value it never offered is a bug that surfaces far
    # from here.
    seen = []
    panel = Panel()
    panel.add(Slider("angle", "Angle", min=0.0, max=90.0, on_change=seen.append))

    panel.handle("angle", 400.0)

    assert seen == [90.0]


def test_clamping_changes_the_version_so_the_renderer_learns_where_the_control_went():
    panel = Panel()
    slider = panel.add(Slider("angle", "Angle", min=0.0, max=90.0, value=90.0))
    panel.handle("angle", 45.0)
    before = panel.version

    panel.handle("angle", 400.0)

    assert slider.value == 90.0
    assert panel.version != before


# ---- concurrency ----------------------------------------------------------------------------


def test_state_is_never_read_half_written():
    # Interactions arrive on the server's thread while Runs are pushed from
    # the bridge's. A reader must see the value and the tone from the same
    # update, never one of each.
    panel = Panel()
    readout = panel.add(Readout("geometry", "Geometry", value="ok", tone="ok"))
    pairs = ((("live", "ok")), (("stale", "bad")))
    stop = threading.Event()

    def write():
        while not stop.is_set():
            for value, tone in pairs:
                readout.set(value, tone)

    writer = threading.Thread(target=write)
    writer.start()
    try:
        seen = {(e["value"], e["tone"]) for _ in range(2000) for e in panel.state()["elements"]}
    finally:
        stop.set()
        writer.join()

    assert seen <= set(pairs)


# ---- routing --------------------------------------------------------------------------------


class _FakeApp:
    """Just enough of `compas_threejs.viewer.App` to record registrations."""

    def __init__(self):
        self.routes = []

    def add_route(self, path, endpoint, methods=("GET",)):
        self.routes.append((path, endpoint, tuple(methods)))


def test_install_registers_a_get_for_state_and_a_post_for_interactions():
    panel = Panel()
    app = _FakeApp()

    panel.install(app)

    assert [(path, methods) for path, _, methods in app.routes] == [
        ("/joint-editor/panel", ("GET",)),
        ("/joint-editor/panel/event", ("POST",)),
    ]


def test_the_event_endpoint_answers_with_the_state_the_interaction_produced():
    # So a renderer learns the authoritative value immediately - a clamped
    # slider, or a readout the handler updated - rather than a poll later.
    panel = Panel()
    panel.add(
        Toggle("ref_sides", "Ref sides", value=False, on_change=lambda _: panel["geometry"].set("redrawn"))
    )
    panel.add(Readout("geometry", "Geometry", value="waiting for a Run"))

    state = panel._event_endpoint({"id": "ref_sides", "value": True})

    assert [e["value"] for e in state["elements"]] == [True, "redrawn"]


def test_an_interaction_for_an_unknown_element_is_a_404_not_a_crash():
    with pytest.raises(HTTPException) as raised:
        Panel()._event_endpoint({"id": "no-such-element", "value": True})

    assert raised.value.status_code == 404


def test_a_handler_that_raises_becomes_a_500_rather_than_a_silent_offline():
    # The overlay renders any failed request as "bridge offline", which on
    # its own would say nothing about what actually broke.
    def boom():
        raise RuntimeError("handler bug")

    panel = Panel()
    panel.add(Button("frame", "Frame view", on_press=boom))

    with pytest.raises(HTTPException) as raised:
        panel._event_endpoint({"id": "frame", "value": None})

    assert raised.value.status_code == 500


def test_a_handler_raising_a_key_error_is_a_500_not_a_404():
    # The 404 path means "the renderer and this list have drifted apart". A
    # handler whose own bug is a KeyError - a dict lookup that missed - must
    # not borrow that status, or a real bug is reported against an element
    # that plainly exists, with a log line naming the wrong cause.
    def boom():
        return {"a": 1}["b"]

    panel = Panel()
    panel.add(Button("frame", "Frame view", on_press=boom))

    with pytest.raises(HTTPException) as raised:
        panel._event_endpoint({"id": "frame", "value": None})

    assert raised.value.status_code == 500


def test_the_panel_endpoints_are_not_shadowed_by_the_overlay_asset_mount():
    # A StaticFiles mount matches everything beneath its path, so these must
    # not live under it - see `frontend`'s note.
    assert not panel_module.STATE_URL.startswith(frontend.OVERLAY_URL + "/")
    assert not panel_module.EVENT_URL.startswith(frontend.OVERLAY_URL + "/")


def test_every_element_type_has_a_renderer_in_the_overlay():
    # Python declaring a type the page cannot draw is a drift the browser
    # reports at runtime and nothing else would catch.
    source = (frontend.overlay_dir() / "overlay.js").read_text()

    for subclass in Element.__subclasses__():
        assert f"{subclass.TYPE}(root" in source, subclass.TYPE


def test_a_choice_reports_changes_only_and_refuses_an_option_it_never_offered():
    picked = []
    panel = Panel()
    choice = panel.add(Choice("mode", "Mode", ["a", "b"], on_change=picked.append))
    before = panel.version

    panel.handle("mode", "a")  # already selected
    assert panel.version == before
    panel.handle("mode", "b")
    choice.set("a")  # from Python: no handler

    assert picked == ["b"]
    assert choice.as_dict() == {"type": "choice", "id": "mode", "label": "Mode", "options": ["a", "b"], "value": "a"}
    with pytest.raises(ValueError, match="no option"):
        panel.handle("mode", "c")


def test_an_element_added_to_a_group_says_so_and_one_in_the_main_group_does_not():
    panel = Panel()
    panel.add(Readout("a", "A"))
    panel.add(Readout("b", "B"), "display")

    assert [e.get("group") for e in panel.state()["elements"]] == [None, "display"]


def test_groups_say_where_they_are_drawn_in_the_order_they_were_added():
    panel = Panel()
    panel.add_group("bar", "toolbar")
    panel.add_group("params", "card", "Parameters")
    panel.add(Readout("r", "R"), "params")
    panel.add(Readout("s", "S"), "loose")

    assert panel.state()["groups"] == [
        {"name": "main", "slot": "card"},
        {"name": "bar", "slot": "toolbar"},
        {"name": "params", "slot": "card", "title": "Parameters"},
        {"name": "loose", "slot": "card"},
    ]
    with pytest.raises(ValueError, match="unknown slot"):
        panel.add_group("nowhere", "sidebar")


def test_a_group_detail_bumps_the_version_only_when_it_changes():
    panel = Panel()
    panel.add_group("cursor", "card", "At cursor")
    before = panel.version

    panel.set_detail("cursor", "line 119")
    after = panel.version
    panel.set_detail("cursor", "line 119")

    assert after == before + 1
    assert panel.version == after
    assert panel.state()["groups"][-1]["detail"] == "line 119"


def test_every_slot_python_uses_has_a_container_in_the_overlay():
    # A group placed in a slot the page has no container for would be drawn nowhere.
    source = (frontend.overlay_dir() / "overlay.js").read_text()

    for slot in SLOTS:
        assert f'"je-{slot}"' in source, slot
