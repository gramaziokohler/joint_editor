"""Which variable the Panel offers a control for, and how a drag reaches the source.

The variable is one in the Joint Module; the drag happens in the browser and
ends as replacement text in the buffer.

The registry is `CONTROLS`, and it is keyed by the Python *type* of the
value a variable holds: a number gets a `Slider`. That is the whole idea -
a control is chosen by what the value is, not by anything the developer has
to declare. Adding a kind is a `Control` subclass plus one entry in that
tuple; if the kind needs an element type the panel does not have yet, that
is `panel.py` plus `overlay.js` as usual (docs/panel.md).

Everything here is a pure function of source text, like `joint_editor.loop`
and for the same reason: the interesting rules - which assignment the cursor
means, what range a value gets, how a float is written back - are worth
testing without a browser, a Worker or VS Code anywhere near them. The
bridge is what wires this to a cursor, a panel and a buffer.

Two rules decide a Knob's range, in this order:

1. The variable says so, in a trailing comment: `depth = 12.0  # [0..40]`.
   Whatever the value does, the range stays where the source put it. The
   syntax is Strata Nova's (ADR-0021), and a range comment that cannot be
   one is reported rather than ignored (`range_diagnostics`).
2. Otherwise it is derived from the value itself, 100% either side, so the
   value you started from sits in the middle of the span. A derived range is
   *held* for as long as the cursor stays on that variable (`find_knob`'s
   `previous`), because a range recomputed from the value it is currently
   producing would slide out from under the thumb dragging it.

A `Knob`'s columns are Python string offsets into its line, not the byte
offsets `ast` reports - see `_char_offset`. An `Edit`'s are UTF-16 code
units, because that is what VS Code counts, and the two differ on a line
with an emoji before the value.
"""

from __future__ import annotations

import ast
import io
import math
import re
import tokenize
from abc import ABC
from abc import abstractmethod
from dataclasses import dataclass
from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any

from joint_editor.panel import Slider

if TYPE_CHECKING:
    from collections.abc import Callable

    from joint_editor.panel import Element

# A value that declares no range gets one this many times itself either
# side, which puts the value in the middle of its own slider.
DERIVED_REACH = 1.0

# Zero has no proportion, so the one value that cannot describe its own
# range gets this much room either side of it.
ZERO_REACH = 1.0

# Roughly how many steps a slider spans, before rounding to a power of ten.
# A hint to the renderer rather than a grid anything enforces (`Slider`).
STEPS = 100

# `depth = 12.0  # [0..40]`, Strata Nova's syntax (ADR-0021). The range has to
# be the entire comment: a prose comment that happens to contain two numbers
# is a comment, not a declaration.
_RANGE = re.compile(r"\[\s*(?P<min>-?\d+(?:\.\d+)?)\s*\.\.\s*(?P<max>-?\d+(?:\.\d+)?)\s*\]")

# The most decimals a declared range writes back, as in Strata Nova.
MAX_DECIMALS = 6


# The augmented assignments whose right-hand side is worth dragging, and how
# each one is written back into a label. Deliberately arithmetic only: `<<=`
# and friends take a literal too, but nobody sweeps a bit shift.
_AUGMENTED = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
    ast.FloorDiv: "//",
    ast.Mod: "%",
    ast.Pow: "**",
}


class Control(ABC):
    """The control one kind of Python value gets, and its shape.

    Shape only - the value itself lives on the `Knob`, because the same
    control outlives any number of values passing through it during a drag.

    `declared` says where the shape came from: True when the source stated
    it, False when it was derived from the value. Only a derived shape is
    ever held across a change (`_hold`), since a declared one cannot drift
    in the first place.
    """

    declared: bool

    @classmethod
    @abstractmethod
    def claim(cls, value: Any, comment: str | None, written: str | None = None) -> Control | None:
        """Build this kind's control for `value`, or None if it isn't its kind.

        `comment` is the trailing comment on the variable's line, `#` and
        all, for a kind whose shape the source can declare. `written` is the
        literal as the source spells it, when there is a source.
        """

    @abstractmethod
    def element(self, id: str, label: str, value: Any, on_change: Callable[[Any], None]) -> Element:
        """The panel element that drives a value of this kind."""

    @abstractmethod
    def update(self, element: Element, value: Any) -> None:
        """Applies a new value to an element this control built.

        The counterpart to `element`, and the reason both are on the control
        rather than on the panel: the same variable with a new value has to
        *update* its element rather than be given a new one, or every tick of
        a drag would replace the control being dragged.
        """

    @abstractmethod
    def literal(self, value: Any) -> str:
        """`value` as the source text that replaces the old literal."""

    @abstractmethod
    def fits(self, value: Any) -> bool:
        """Whether this shape can still express `value`.

        A shape that cannot has to be recomputed rather than held: a slider
        showing its own maximum while the source says 500 is a control
        lying about the code it drives.
        """


@dataclass(frozen=True)
class NumberControl(Control):
    """A number, dragged on a `Slider`.

    `decimals` is how many every value is written back with, fixed for the
    life of the control so a drag never changes how the literal is spelled.
    Zero is what keeps `spacing = 20` from becoming `spacing = 20.3`: a
    variable written as an int stays an int, unless its declared range has
    a decimal point, in which case fractions were asked for explicitly.
    """

    minimum: float
    maximum: float
    step: float
    decimals: int
    declared: bool

    @property
    def integral(self) -> bool:
        """Whether every value this control writes is an int."""
        return self.decimals == 0

    @classmethod
    def claim(
        cls, value: Any, comment: str | None, written: str | None = None, *, zero_reach: float | None = None
    ) -> NumberControl | None:
        """Build a slider's range for `value`, or None if it is not a number.

        `zero_reach` is the room a zero gets either side, where something knows its scale.
        """
        # `bool` is an `int` in Python and is emphatically not a number to
        # drag; it wants a `Toggle`, which is a kind this registry doesn't
        # have yet. Claiming it here would give it a slider from 0 to 2.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None

        integral = isinstance(value, int)
        stated = _declared_range(comment)
        if stated is None:
            low, high = _derived_range(float(value), zero_reach)
            step = _step_for(high - low, integral=integral)
            # As many decimals as the step can distinguish, and never zero of
            # them: `angle = 35.0` written back as `35` would silently change
            # the variable's type on the way past.
            decimals = 0 if integral else max(1, -math.floor(math.log10(step)))
            return cls(low, high, step, decimals, declared=False)

        # Strata Nova's rule: a point anywhere in the value or the bounds makes
        # it a float, and the most decimals written there is its step.
        low_text, high_text = stated
        texts = (written or repr(value), low_text, high_text)
        if integral and not any("." in text for text in texts):
            return cls(float(low_text), float(high_text), 1.0, 0, declared=True)
        decimals = min(MAX_DECIMALS, max(1, *(_decimals(text) for text in texts)))
        return cls(float(low_text), float(high_text), 10.0**-decimals, decimals, declared=True)

    def element(self, id: str, label: str, value: Any, on_change: Callable[[Any], None]) -> Element:
        """Build the `Slider` that drives this number."""
        return Slider(
            id, label, min=self.minimum, max=self.maximum, step=self.step, value=value, on_change=on_change
        )

    def update(self, element: Element, value: Any) -> None:
        """Move the slider this control built to `value`."""
        if not isinstance(element, Slider):
            message = f"a NumberControl drives a Slider, not a {type(element).__name__}"
            raise TypeError(message)
        element.set(float(value))

    def literal(self, value: Any) -> str:
        """Render `value`, clamped to the slider's range, as source text."""
        value = min(self.maximum, max(self.minimum, float(value)))
        return f"{value:.{self.decimals}f}" if self.decimals else str(round(value))

    def fits(self, value: Any) -> bool:
        """Whether `value` is a number this slider's range already covers."""
        return isinstance(value, (int, float)) and self.minimum <= float(value) <= self.maximum


# The registry. Order matters only where two kinds could claim the same
# value, which none do today.
CONTROLS: tuple[type[Control], ...] = (NumberControl,)


@dataclass(frozen=True)
class Edit:
    """One replacement in the Joint Module's buffer: the literal a Knob just rewrote.

    `line` is 1-based like a `Diagnostic`'s; `start` and `end` are UTF-16
    code unit offsets into that line, which is how VS Code counts columns.
    """

    line: int
    start: int
    end: int
    text: str

    def as_dict(self) -> dict:
        """Represent this edit as the plain values the extension's bridge sends."""
        return {"line": self.line, "start": self.start, "end": self.end, "text": self.text}


@dataclass(frozen=True)
class Knob:
    """A variable the Panel is currently offering a control for.

    Where its literal is in the source, what it holds, and what drives it.

    `name` is the variable; `label` is what the panel says, which is the same
    thing except for an augmented assignment, where the number is an
    increment rather than the value - `self.setback += 10` reads as
    "self.setback +=" beside a slider showing 10, because a slider labelled
    "self.setback" showing 10 while `self.setback` is 50 is a control lying
    about the line it came from.
    """

    name: str
    label: str
    line: int
    start: int
    end: int
    value: Any
    control: Control

    @property
    def shape(self) -> tuple:
        """What has to stay the same for this to be the same control on screen.

        Deliberately excludes `value`, which changes on every tick of a drag,
        and the span, which moves whenever the literal's text gets shorter or
        longer.
        """
        return (self.name, self.label, self.line, self.control)

    def element(self, id: str, on_change: Callable[[Any], None]) -> Element:
        """The panel element for this Knob, labelled as the source writes it.

        The developer is looking at the line it came from.
        """
        return self.control.element(id, self.label, self.value, on_change)


def find_knob(source: str, line: int, previous: Knob | None = None) -> Knob | None:
    """The Knob for the assignment the cursor is in, if it has one.

    `line` is 1-based, as VS Code's cursor is not; the bridge converts.
    Returns None for anything that isn't a plain `name = <literal>` whose
    value some kind in `CONTROLS` claims - which includes the common case of
    source that doesn't parse, because the developer is mid-keystroke.

    `previous` is the Knob this one replaces, and exists to keep a *derived*
    range still: recomputing it from a value the slider is producing would
    halve the range every time you dragged to the middle of it. It is only
    held while the cursor is on the same variable and the value still fits.
    """
    if line is None:
        return None
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None

    # Every assignment on the line, not just the first: `x = "a"; y = 5` has
    # two, and the one with a control is the one the developer means.
    for assignment in assignments_at(tree, line):
        name, label, node = assignment.name, assignment.label, assignment.value
        # Everything downstream rewrites one line in place, so a value spread
        # over several of them is not a Knob - it is an edit.
        if node.lineno != node.end_lineno:
            continue
        try:
            value = ast.literal_eval(node)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            # A call, a name, an expression: not a literal, so there is
            # nothing a control could write back.
            continue

        text = _lines(source)[node.lineno - 1]
        start = _char_offset(text, node.col_offset)
        end = _char_offset(text, node.end_col_offset or node.col_offset)
        control = _claim(value, _comment_on(source, node.lineno), text[start:end])
        if control is None:
            continue

        return _hold(
            Knob(name=name, label=label, line=node.lineno, start=start, end=end, value=value, control=control),
            previous,
        )
    return None


def turn(source: str, knob: Knob, value: Any) -> tuple[str, Edit]:
    """Rewrite the Knob's literal to `value`, returning the new source and the Edit.

    The Edit is what reaches VS Code; the new source is what gets Run. Both
    from one place, so the buffer and the geometry can never be showing two
    different numbers.
    """
    lines = _lines(source)
    if not 0 < knob.line <= len(lines):
        message = f"knob {knob.name!r} points at line {knob.line}, which this source does not have"
        raise ValueError(message)
    text = lines[knob.line - 1]
    if not knob.start <= knob.end <= len(text):
        message = f"knob {knob.name!r} spans {knob.start}:{knob.end}, outside its own line"
        raise ValueError(message)

    literal = knob.control.literal(value)
    lines[knob.line - 1] = text[: knob.start] + literal + text[knob.end :]
    edit = Edit(line=knob.line, start=_utf16(text[: knob.start]), end=_utf16(text[: knob.end]), text=literal)
    return "\n".join(lines), edit


def range_diagnostics(source: str) -> list[tuple[int, str]]:
    """What is wrong with each range comment in `source`, as (line, message).

    A range comment is a trailing comment that starts with `[` and has `..`
    in it: `# [0..40]`, and also the typos `# [40..0]` and `# [0..]`. Only
    those are checked, so a commented-out list (`# [1, 2, 3]`) is left alone.
    A range comment the Knob cannot use still leaves a working slider with a
    derived range; these say why it is not the declared one. Source that
    does not parse has a problem of its own and gets none of these.
    """
    try:
        ast.parse(source)
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, ValueError, tokenize.TokenError):
        return []

    problems = []
    for token in tokens:
        text = token.string.lstrip("#").strip()
        if token.type != tokenize.COMMENT or not text.startswith("[") or ".." not in text:
            continue
        line = token.start[0]
        matched = _RANGE.fullmatch(text)
        if matched is None:
            problems.append((line, "Expected a range such as # [0..20] or # [0.0..1.0]."))
            continue
        low_text, high_text = matched.group("min"), matched.group("max")
        if not float(high_text) > float(low_text):
            problems.append((line, f"[{low_text}..{high_text}] runs backwards: put the smaller number first."))
            continue
        knob = find_knob(source, line)
        if knob is None or knob.line != line or not knob.control.declared:
            problems.append((line, "A range needs a number assigned on its line, such as depth = 12.0  # [0..40]."))
        elif not float(low_text) <= knob.value <= float(high_text):
            written = _lines(source)[line - 1][knob.start : knob.end]
            problems.append((line, f"{written} is outside [{low_text}..{high_text}]."))
    return problems


# ---- finding the assignment ---------------------------------------------------------------------


@dataclass(frozen=True)
class Assignment:
    """One assignment the cursor is inside, as `assignments_at` reports it.

    The shared answer to "which variable is the cursor on", which two
    features ask (ADR-0014): a `Knob` when the value is a literal some
    `Control` claims, and a `Probe` (`joint_editor.probes`) when it is not.

    `statement` is the whole assignment, which is what an injected
    observation is placed after; `value` is its right-hand side, which is
    what a literal is read from. `label` differs from `name` only for an
    augmented assignment - see `Knob`.
    """

    name: str
    label: str
    statement: ast.stmt
    value: ast.expr


def _target_name(target: ast.expr) -> str | None:
    """The name an assignment writes to, as it is written in the source.

    `depth`, `self.depth`, `self.cut.depth`. None for anything that is not a
    plain dotted name.

    A `Joint` keeps its numbers on itself - `self.taper = 4.0` in `__init__`
    is where a joint's own constants actually live - so a Knob that only
    understood bare names would miss the case the tool exists for.

    Subscripts stop here (`config["depth"] = 4.0`): the key is an expression
    of its own, and one that is not a constant has no stable identity to be
    the same Knob across two keystrokes.
    """
    parts = []
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if not isinstance(target, ast.Name):
        return None
    parts.append(target.id)
    return ".".join(reversed(parts))


def assignments_at(tree: ast.AST, line: int) -> list[Assignment]:
    """Every assignment containing `line`, tightest first.

    Any nesting level, and any dotted target: a local in `add_features` and
    an attribute set in `__init__` are both as draggable as a module
    constant, because the rewrite is textual and the Run that follows is a
    fresh one either way. Only a single target, though - `a = b = 5` and
    `a, b = 5, 6` both make "the variable at the cursor" ambiguous, and a
    control for something ambiguous is worse than none.

    An augmented assignment counts, because the number in it is as much a
    literal on a line as any other - it just carries its operator into the
    label rather than pretending to be the variable's value.
    """
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            name, value = _target_name(node.targets[0]), node.value
            label = name
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            name, value = _target_name(node.target), node.value
            label = name
        elif isinstance(node, ast.AugAssign):
            name, value = _target_name(node.target), node.value
            operator = _AUGMENTED.get(type(node.op))
            label = None if name is None or operator is None else f"{name} {operator}="
        else:
            continue
        if name is None or label is None:
            continue
        end = node.end_lineno or node.lineno
        if node.lineno <= line <= end:
            found.append((end - node.lineno, node.col_offset, Assignment(name, label, node, value)))
    # Tightest span first, then leftmost: a one-line assignment inside a
    # multi-line one is the one the cursor is actually in.
    return [assignment for _, _, assignment in sorted(found, key=lambda f: f[:2])]


def _claim(value: Any, comment: str | None, written: str) -> Control | None:
    for control in CONTROLS:
        claimed = control.claim(value, comment, written)
        if claimed is not None:
            return claimed
    return None


def _hold(knob: Knob, previous: Knob | None) -> Knob:
    """Reuse `previous`'s shape when this is the same variable.

    Only when that shape was derived rather than declared - see `find_knob`.
    """
    if previous is None or previous.control.declared or knob.control.declared:
        return knob
    if (knob.name, knob.line) != (previous.name, previous.line):
        return knob
    if type(previous.control) is not type(knob.control):
        return knob
    # A value typed in by hand can land outside the range being held, and
    # then holding it would be a control that cannot reach its own variable.
    if not previous.control.fits(knob.value):
        return knob
    return replace(knob, control=previous.control)


# ---- ranges ---------------------------------------------------------------------------------------


def _derived_range(value: float, zero_reach: float | None = None) -> tuple[float, float]:
    """A range reaching `DERIVED_REACH` either side of `value`, for an undeclared number."""
    reach = abs(value) * DERIVED_REACH if value else zero_reach or ZERO_REACH
    return value - reach, value + reach


def _step_for(span: float, *, integral: bool) -> float:
    """A step dividing `span` into roughly `STEPS`, rounded down to a power of ten.

    So the numbers a drag produces are ones a developer would have typed.
    Never below 1 for a variable that has to stay an int.
    """
    raw = span / STEPS if span > 0 else 0.0
    step = 10.0 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    return float(max(1, round(step))) if integral else step


def _declared_range(comment: str | None) -> tuple[str, str] | None:
    """The bounds a trailing comment declares, as written, or None if it declares none.

    A comment that looks like a range but cannot be one - `# [40..0]` - is
    no range here: the fallback is a working slider, and `range_diagnostics`
    is what tells the developer about the typo.
    """
    if comment is None:
        return None
    matched = _RANGE.fullmatch(comment.lstrip("#").strip())
    if matched is None or not float(matched.group("max")) > float(matched.group("min")):
        return None
    return matched.group("min"), matched.group("max")


def _decimals(number: str) -> int:
    """How many decimals `number` is written with: `0.25` has 2, `12` and `1e3` none."""
    fraction = number.partition(".")[2]
    return len(fraction) - len(fraction.lstrip("0123456789"))


# ---- source text ----------------------------------------------------------------------------------


def _lines(source: str) -> list[str]:
    r"""Split the way Python splits source, which is on "\n" and nothing else.

    `str.splitlines` also breaks on form feed and a handful of unicode
    separators, none of which end a line as far as `ast`'s line numbers are
    concerned - and a disagreement about that is an edit landing on the wrong
    line. A "\r" stays where it is, at the end of its line.
    """
    return source.split("\n")


def _char_offset(line: str, byte_offset: int) -> int:
    """Convert one of `ast`'s UTF-8 byte column offsets into a character offset.

    `ast` counts UTF-8 bytes into the line; `str` slicing counts characters.
    The two are equal until a line contains something non-ASCII before the
    value - a comment in German, a string with an arrow in it - at which
    point every edit on that line lands a few columns off. (VS Code counts
    neither: see `_utf16`.)
    """
    if byte_offset <= 0:
        return 0
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8", errors="ignore"))


def _utf16(text: str) -> int:
    """How many UTF-16 code units `text` is, which is how VS Code counts columns.

    One per character, except a character beyond the Basic Multilingual Plane
    - an emoji - which is two. A Python offset sent as is would land an edit
    one column off for every such character before the value.
    """
    return len(text.encode("utf-16-le")) // 2


def _comment_on(source: str, line: int) -> str | None:
    """The trailing comment on `line`, `#` included.

    Tokenized rather than found with a regex, so a `#` inside a string on
    the same line is a `#` inside a string. The source has already parsed by
    the time this is called, so tokenizing it again is not expected to fail;
    if it somehow does, a missing comment costs a derived range, not a Knob.
    """
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and token.start[0] == line:
                return token.string
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None
    return None
