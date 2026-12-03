from __future__ import annotations

import ast
import operator
import re
from fractions import Fraction

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CANDIDATE = re.compile(r"[\d(][\d\s.,/+\-*×xX÷:()]*[\d)]")


def _normalize(expr: str) -> str:
    expr = re.sub(r"(?<=\d),(?=\d)", ".", expr)
    expr = re.sub(r"(?<=[\d)])\s*[xX×]\s*(?=[\d(])", "*", expr)
    return expr.replace("÷", "/").replace(":", "/")


def _eval(node: ast.AST) -> Fraction:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return Fraction(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    raise ValueError("unsupported")


def _format(v: Fraction, decimal: bool) -> str:
    if v.denominator == 1:
        return str(v.numerator)
    if decimal and 10**6 % v.denominator == 0:
        return format(float(v), "g").replace(".", ",")
    return f"{v.numerator}/{v.denominator}"


def _is_plain_fraction(expr: str) -> bool:
    return re.fullmatch(r"\s*\d+\s*/\s*\d+\s*", expr) is not None


def solve(question_text: str) -> str | None:
    """The value of the single arithmetic expression in the question, or None if there is not exactly one."""
    found = []
    for m in _CANDIDATE.finditer(question_text):
        raw = m.group().strip()
        expr = _normalize(raw)
        if len(re.findall(r"\d+(?:\.\d+)?", expr)) < 2 or not re.search(r"[+\-*/]", expr) or _is_plain_fraction(raw):
            continue
        try:
            value = _eval(ast.parse(expr, mode="eval").body)
        except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
            continue
        found.append(_format(value, decimal="." in expr))
    return found[0] if len(found) == 1 else None
