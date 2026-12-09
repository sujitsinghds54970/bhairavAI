import ast
import math
import operator
from collections.abc import Callable

_BINARY_OPERATORS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_MAX_ABS_RESULT = 1e100


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            raise ValueError("Boolean values are not supported")
        result = float(node.value)
    elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("Exponent magnitude must not exceed 12")
        result = _BINARY_OPERATORS[type(node.op)](left, right)
    elif isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        result = _UNARY_OPERATORS[type(node.op)](_evaluate(node.operand))
    else:
        raise ValueError("Expression contains an unsupported operation")

    if not math.isfinite(result) or abs(result) > _MAX_ABS_RESULT:
        raise ValueError("Calculation result is outside the supported numeric range")
    return result


def calculator(expression: str) -> float:
    normalized = expression.strip()
    if not normalized or len(normalized) > 300:
        raise ValueError("Expression must contain between 1 and 300 characters")
    try:
        parsed = ast.parse(normalized, mode="eval")
        return _evaluate(parsed.body)
    except (ArithmeticError, SyntaxError) as exc:
        raise ValueError("Expression is invalid or cannot be calculated") from exc
