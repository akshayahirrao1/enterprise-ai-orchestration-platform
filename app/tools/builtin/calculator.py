"""
Safe AST-based Calculator Tool (never uses eval/exec).
"""

import ast
import math
import operator
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.tools.base import BaseTool, ErrorBehavior, Role, ToolContext

_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}

_SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}


def _eval_ast_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTANTS:
        return _SAFE_CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_ast_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent exceeds safe limit (max |exp| = 100).")
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ValueError("Division by zero is not allowed.")
        return float(_BINARY_OPS[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        func_name = node.func.id
        if func_name in _SAFE_FUNCS and not node.keywords:
            args = [_eval_ast_node(arg) for arg in node.args]
            return float(_SAFE_FUNCS[func_name](*args))
    raise ValueError("Unsupported or unsafe mathematical expression.")


class CalculatorInput(BaseModel):
    expression: str = Field(
        ...,
        min_length=1,
        max_length=256,
        description="Arithmetic expression to evaluate safely, e.g. '(120 * 1.15) / 4'",
    )


class CalculatorOutput(BaseModel):
    expression: str
    result: float


class CalculatorTool(BaseTool):
    """Evaluates mathematical expressions safely via Python AST parsing."""

    name = "calculator"
    description = (
        "Safely evaluate arithmetic expressions (+, -, *, /, %, **, sqrt, round, min, max)."
    )
    input_schema = CalculatorInput
    output_schema = CalculatorOutput
    allowed_roles: set[Role] = {"ADMIN", "ENGINEER", "USER", "READ_ONLY"}
    timeout_seconds = 2.0
    error_behavior: ErrorBehavior = "return_error"

    async def run(self, validated_input: BaseModel, context: ToolContext) -> CalculatorOutput:
        assert isinstance(validated_input, CalculatorInput)
        try:
            tree = ast.parse(validated_input.expression.strip(), mode="eval")
        except SyntaxError as exc:
            raise ValueError(f"Invalid mathematical syntax: {exc.msg}") from exc

        result: Any = _eval_ast_node(tree)
        return CalculatorOutput(
            expression=validated_input.expression.strip(),
            result=round(float(result), 10),
        )
