"""Which variable the cursor asks a Run about, and what the Run is asked to run -
`joint_editor.probes`.

The primary seam for the Probe half of ADR-0014, and pure for the same
reason `test_knobs` is: both halves are functions of source text, so the
rules - which variable, where the observation goes, what stays where it was
- are testable with no Worker, no viewport and no VS Code. What the observed
value turns out to *be* is `test_run`'s.
"""
from __future__ import annotations

import ast

import pytest

from joint_editor.knobs import find_knob
from joint_editor.probes import OBSERVER
from joint_editor.probes import Probe
from joint_editor.probes import find_probe
from joint_editor.probes import instrument


def _observed(source: str, probe: Probe) -> list[tuple[str, object]]:
    """Run the instrumented `source` and return what the observer was handed.

    Plain `exec` rather than a Run: what is under test here is the
    instrumentation, and a Joint Module would only add a geometry kernel
    between the insertion and the proof it fired.
    """
    seen: list[tuple[str, object]] = []
    namespace = {OBSERVER: lambda name, value: seen.append((name, value))}
    exec(compile(instrument(source, probe), "<test>", "exec"), namespace)  # noqa: S102
    return seen


# ---- which variable the cursor is on ------------------------------------------------------------


def test_a_variable_whose_value_is_not_a_literal_gets_a_probe():
    probe = find_probe("face = self.ref_sides[2]\n", 1)

    assert probe == Probe(name="face", line=1)


def test_a_literal_is_a_knob_and_therefore_not_a_probe():
    # The two are outcomes of one question (ADR-0014), and the Knob is the
    # better answer where there is one: it can be dragged, and it needs no
    # Run to say what it holds.
    source = "depth = 12.0\n"

    assert find_knob(source, 1) is not None
    assert find_probe(source, 1) is None


def test_a_value_no_control_claims_yet_is_still_not_a_probe():
    # A string has no `Control`, so it has no Knob either - but the source
    # already says what it holds, and a readout repeating it would be noise.
    assert find_probe('name = "cross_beam"\n', 1) is None


def test_an_attribute_is_probed_under_the_name_the_source_writes():
    probe = find_probe("def f(self):\n    self.plane = compute()\n", 2)

    assert probe == Probe(name="self.plane", line=2)


def test_an_augmented_assignment_is_probed_for_what_the_variable_becomes():
    # Unlike a Knob, which labels the *increment*: a Probe reports the value
    # the name holds afterwards, which is the only thing there is to read.
    probe = find_probe("def f(self):\n    self.setback += offset\n", 2)

    assert probe == Probe(name="self.setback", line=2)


def test_a_multi_line_assignment_is_probed_from_any_of_its_lines():
    # Unlike a Knob, which needs one line because it rewrites one in place.
    source = "def f(self):\n    face = compute(\n        self.beam,\n    )\n"

    assert find_probe(source, 3) == Probe(name="face", line=2)


def test_a_line_with_no_assignment_on_it_has_no_probe():
    assert find_probe("face = compute()\n\nprint(face)\n", 3) is None


def test_an_ambiguous_target_has_no_probe():
    assert find_probe("a = b = compute()\n", 1) is None
    assert find_probe("a, b = compute()\n", 1) is None


def test_a_subscript_target_has_no_probe():
    assert find_probe('config["depth"] = compute()\n', 1) is None


def test_source_that_does_not_parse_has_no_probe():
    assert find_probe("face = compute(\n", 1) is None


# ---- what the Run is given ----------------------------------------------------------------------


def test_the_observation_fires_where_the_name_is_bound():
    seen = _observed("face = 1 + 1\n", Probe(name="face", line=1))

    assert seen == [("face", 2)]


def test_an_attribute_is_read_back_rather_than_captured():
    # What comes out is what the object holds afterwards, which is what the
    # joint goes on to use - a property or a `__setattr__` gets the last word.
    source = (
        "class Holder:\n"
        "    def __setattr__(self, name, value):\n"
        "        object.__setattr__(self, name, value * 10)\n"
        "\n"
        "h = Holder()\n"
        "h.depth = 4\n"
    )

    seen = _observed(source, Probe(name="h.depth", line=6))

    assert seen == [("h.depth", 40)]


def test_a_probed_line_in_a_loop_is_observed_every_time_it_runs():
    source = "for i in range(3):\n    doubled = i * 2\n"

    seen = _observed(source, Probe(name="doubled", line=2))

    assert seen == [("doubled", 0), ("doubled", 2), ("doubled", 4)]


def test_a_probed_line_in_a_branch_not_taken_is_observed_never():
    source = "if False:\n    face = compute()\n"

    assert _observed(source, Probe(name="face", line=2)) == []


def test_the_observation_is_reachable_from_inside_a_function():
    # It resolves through the module's globals, which is where the Run seeds
    # it - so nesting has no bearing on whether a variable can be observed.
    source = "def f():\n    face = 7\n    return face\n\nf()\n"

    seen = _observed(source, Probe(name="face", line=2))

    assert seen == [("face", 7)]


def test_the_observation_lands_after_its_own_assignment_and_before_the_next():
    source = "face = 1\nother = 2\n"

    tree = instrument(source, Probe(name="face", line=1))

    kinds = [type(node).__name__ for node in tree.body]
    assert kinds == ["Assign", "Expr", "Assign"]


# ---- and what it does not disturb ---------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "face = compute()\nboom = 1 / 0\n",
        "face = compute()  # a trailing comment owns the end of this line\nboom = 1 / 0\n",
        "def f():\n    face = compute()\n    boom = 1 / 0\n",
    ],
)
def test_every_other_line_keeps_the_number_it_had(source: str):
    # The whole reason the insertion is into the tree rather than into the
    # text: a statement spliced in as text moves every line after it, and
    # the editor's diagnostics point at these numbers.
    probe = Probe(name="face", line=source.count("\n", 0, source.index("face")) + 1)

    before = {node.lineno for node in ast.walk(ast.parse(source)) if isinstance(node, ast.stmt)}
    after = {node.lineno for node in ast.walk(instrument(source, probe)) if isinstance(node, ast.stmt)}

    assert before <= after


def test_the_inserted_node_borrows_its_assignment_s_line():
    tree = instrument("face = compute()\nother = 2\n", Probe(name="face", line=1))

    assert [node.lineno for node in tree.body] == [1, 1, 2]


def test_a_probe_pointing_at_a_line_the_source_no_longer_has_inserts_nothing():
    # The ordinary state of a buffer edited since the cursor last moved -
    # the Run observes nothing rather than failing.
    source = "face = 1\n"

    tree = instrument(source, Probe(name="face", line=99))

    assert ast.unparse(tree) == ast.unparse(ast.parse(source))


def test_a_probe_naming_a_variable_that_moved_lines_inserts_nothing():
    tree = instrument("other = 1\nface = 2\n", Probe(name="face", line=1))

    assert [type(node).__name__ for node in tree.body] == ["Assign", "Assign"]


def test_instrumenting_source_that_does_not_parse_raises():
    with pytest.raises(SyntaxError):
        instrument("face = compute(\n", Probe(name="face", line=1))
