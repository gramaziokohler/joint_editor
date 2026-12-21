"""Expressions: what the user types in a parameter or a step's number field.

An expression is a small piece of Python: numbers, ``+ - * / // % **``, comparisons,
``and``/``or``/``not``, ``a if condition else b``, a few functions, and names:

- a parameter: ``mill_depth``,
- a measurement of a beam, by its role: ``main_beam.width``, ``cross_beam.side_depth``,
- ``angle``: the angle between the two beams' centerlines, in degrees.

Expressions are never evaluated here. They are checked, and translated into the code of the
generated joint (``mill_depth`` -> ``self.mill_depth``); the preview runs that code.
"""
from __future__ import annotations

import ast
import keyword
from typing import ClassVar

#: A beam's measurements: name -> (description, code template; {beam} is ``self.<role>``)
MEASUREMENTS = {
    "width": ("the beam's width", "{beam}.width"),
    "height": ("the beam's height", "{beam}.height"),
    "length": ("the beam's length", "{beam}.length"),
    "side_width": (
        "the beam's size along its reference side",
        "{beam}.get_dimensions_relative_to_side({index})[0]",
    ),
    "side_depth": (
        "the beam's size across its reference side (normal to it)",
        "{beam}.get_dimensions_relative_to_side({index})[1]",
    ),
}

#: Functions an expression may call: name -> (code template, description). Angles in degrees.
FUNCTIONS = {
    "min": ("min({args})", "the smallest value"),
    "max": ("max({args})", "the largest value"),
    "abs": ("abs({args})", "the absolute value"),
    "sqrt": ("math.sqrt({args})", "the square root"),
    "sin": ("math.sin(math.radians({args}))", "the sine of an angle in degrees"),
    "cos": ("math.cos(math.radians({args}))", "the cosine of an angle in degrees"),
    "tan": ("math.tan(math.radians({args}))", "the tangent of an angle in degrees"),
}

#: Names an expression may use besides parameters and beams
CONSTANTS = {"pi": "math.pi", "True": "True", "False": "False"}

#: The angle between the beams, in degrees
ANGLE = "angle"

#: Names a parameter may not take
RESERVED = {ANGLE, "self", "math", "features", "elements", "location", "name", "topology", "guid", "beams", *FUNCTIONS, *CONSTANTS}

_OPERATORS = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call,
    ast.Name, ast.Attribute, ast.Constant, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Not,
    ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)  # fmt: skip


class ExpressionError(ValueError):
    """An expression that can't be used, with a message for the user."""


def is_identifier(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name)


class Expression:
    """A checked expression.

    Parameters
    ----------
    text : str
        What the user typed.
    roles : list of str
        The beams' roles, e.g. ``["main_beam", "cross_beam"]``.
    parameters : collection of str
        The names of the parameters it may use.

    Attributes
    ----------
    parameters : set of str
        The parameters it uses.
    beams : set of str
        The roles of the beams it measures.
    uses_angle : bool
        Whether it uses the angle between the beams.

    Raises
    ------
    ExpressionError
        If it is empty, not an expression, or uses something unknown.
    """

    def __init__(self, text, roles, parameters):
        self.text = str(text).strip()
        if not self.text:
            raise ExpressionError("Empty: type a number or an expression")
        try:
            self._tree = ast.parse(self.text, mode="eval")
        except SyntaxError as error:
            raise ExpressionError(f"Not an expression: {error.msg}") from None
        self.parameters = set()
        self.beams = set()
        self.uses_angle = False
        self._check(self._tree, list(roles), set(parameters))

    def _check(self, tree, roles, parameters):
        for node in ast.walk(tree):
            if not isinstance(node, _OPERATORS):
                raise ExpressionError(f"Not allowed in an expression: {type(node).__name__}")
            if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, bool)):
                raise ExpressionError("Only numbers and True/False")
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                    raise ExpressionError(f"Unknown function; use one of {', '.join(FUNCTIONS)}")
                if node.keywords or not node.args:
                    raise ExpressionError(f"{node.func.id}() takes values, e.g. {node.func.id}(a, b)")
            if isinstance(node, ast.Attribute):
                if not isinstance(node.value, ast.Name) or node.value.id not in roles:
                    raise ExpressionError(f"Measure a beam by its role: {', '.join(r + '.width' for r in roles)}")
                if node.attr not in MEASUREMENTS:
                    raise ExpressionError(f"A beam has no {node.attr!r}; use one of {', '.join(MEASUREMENTS)}")
                self.beams.add(node.value.id)
        called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        measured = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Name) or id(node) in called or id(node) in measured:
                continue
            if node.id in parameters:
                self.parameters.add(node.id)
            elif node.id == ANGLE:
                self.uses_angle = True
            elif node.id in roles:
                raise ExpressionError(f"{node.id} is a beam: measure it, e.g. {node.id}.width")
            elif node.id not in CONSTANTS:
                raise ExpressionError(f"Unknown name {node.id!r}")

    @property
    def literal(self):
        """Its value if it is a plain number or bool (``20``, ``-1.5``, ``True``), else None."""
        body = self._tree.body
        if isinstance(body, ast.Constant):
            return body.value
        if isinstance(body, ast.UnaryOp) and isinstance(body.op, (ast.USub, ast.UAdd)) and isinstance(body.operand, ast.Constant):
            value = body.operand.value
            if isinstance(value, bool):
                return None
            return -value if isinstance(body.op, ast.USub) else value
        return None

    @property
    def uses_math(self) -> bool:
        return any((isinstance(node, ast.Call) and node.func.id not in ("min", "max", "abs")) or (isinstance(node, ast.Name) and node.id == "pi") for node in ast.walk(self._tree))

    def code(self, ref_side_index) -> str:
        """The expression as code of the generated joint.

        Parameters
        ----------
        ref_side_index : callable
            ``ref_side_index(role)`` -> the code of that beam's reference side index.
        """
        return _Translator(ref_side_index).visit(self._tree.body)


class _Translator(ast.NodeVisitor):
    """Writes an expression's tree as code of the joint, with as few parentheses as needed."""

    # Operator precedence, lowest first (Python's)
    _PRECEDENCE: ClassVar[dict] = {
        ast.IfExp: 1, ast.Or: 2, ast.And: 3, ast.Not: 4, ast.Compare: 5,
        ast.Add: 10, ast.Sub: 10, ast.Mult: 11, ast.Div: 11, ast.FloorDiv: 11, ast.Mod: 11,
        ast.USub: 12, ast.UAdd: 12, ast.Pow: 13,
    }  # fmt: skip
    _SYMBOLS: ClassVar[dict] = {
        ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**",
        ast.USub: "-", ast.UAdd: "+", ast.Not: "not ", ast.And: "and", ast.Or: "or",
        ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
    }  # fmt: skip

    def __init__(self, ref_side_index):
        self.ref_side_index = ref_side_index

    def _precedence(self, node):
        if isinstance(node, ast.BinOp):
            return self._PRECEDENCE[type(node.op)]
        if isinstance(node, ast.UnaryOp):
            return self._PRECEDENCE[type(node.op)]
        if isinstance(node, ast.BoolOp):
            return self._PRECEDENCE[type(node.op)]
        if isinstance(node, (ast.IfExp, ast.Compare)):
            return self._PRECEDENCE[type(node)]
        return 100

    def _wrapped(self, node, minimum):
        code = self.visit(node)
        return f"({code})" if self._precedence(node) < minimum else code

    def visit_Constant(self, node):
        return repr(node.value)

    def visit_Name(self, node):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        return f"self.{node.id}"  # a parameter, or the angle (a property of the joint)

    def visit_Attribute(self, node):
        role = node.value.id
        template = MEASUREMENTS[node.attr][1]
        return template.format(beam=f"self.{role}", index=self.ref_side_index(role))

    def visit_Call(self, node):
        args = ", ".join(self.visit(arg) for arg in node.args)
        return FUNCTIONS[node.func.id][0].format(args=args)

    def visit_BinOp(self, node):
        precedence = self._precedence(node)
        symbol = self._SYMBOLS[type(node.op)]
        if isinstance(node.op, ast.Pow):  # right-associative
            return f"{self._wrapped(node.left, precedence + 1)} ** {self._wrapped(node.right, precedence)}"
        return f"{self._wrapped(node.left, precedence)} {symbol} {self._wrapped(node.right, precedence + 1)}"

    def visit_UnaryOp(self, node):
        precedence = self._precedence(node)
        return f"{self._SYMBOLS[type(node.op)]}{self._wrapped(node.operand, precedence)}"

    def visit_BoolOp(self, node):
        precedence = self._precedence(node)
        symbol = f" {self._SYMBOLS[type(node.op)]} "
        return symbol.join(self._wrapped(value, precedence + 1) for value in node.values)

    def visit_Compare(self, node):
        precedence = self._precedence(node)
        parts = [self._wrapped(node.left, precedence + 1)]
        for op, right in zip(node.ops, node.comparators):
            parts.append(f"{self._SYMBOLS[type(op)]} {self._wrapped(right, precedence + 1)}")
        return " ".join(parts)

    def visit_IfExp(self, node):
        return f"{self._wrapped(node.body, 2)} if {self._wrapped(node.test, 2)} else {self._wrapped(node.orelse, 1)}"
