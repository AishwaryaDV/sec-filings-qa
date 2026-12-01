"""The calculator the model must use for arithmetic (brief: Calculator).

One tool, ``calculate(op, a, b)``, in decimal arithmetic:
- ``pct_change``: percentage change from a (previous) to b (current), (b - a) / a * 100
- ``ratio``: a / b
- ``difference``: a - b
A zero denominator is refused rather than answered. Results are rounded to 4 decimal places;
the number check accepts an answer that rounds a result to fewer places.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel

Op = Literal["pct_change", "ratio", "difference"]
PLACES = Decimal("0.0001")

FORMULAS = {
    "pct_change": "({b} - {a}) / {a} x 100 = {result}%",
    "ratio": "{a} / {b} = {result}",
    "difference": "{a} - {b} = {result}",
}

# The tool as the model sees it (neutral shape: name, description, input_schema).
CALCULATE_TOOL = {
    "name": "calculate",
    "description": (
        "Do arithmetic on two figures taken from the evidence. Never compute in your head. "
        "op: pct_change = percentage change from a (the earlier figure) to b (the later one); "
        "ratio = a / b; difference = a - b. Pass plain numbers in the same unit, for example "
        "680985 and 713163 for two revenue figures in millions."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["pct_change", "ratio", "difference"]},
            "a": {"type": "number"},
            "b": {"type": "number"},
        },
        "required": ["op", "a", "b"],
        "additionalProperties": False,
    },
}


class CalcError(ValueError):
    """A calculation that cannot be done (zero denominator, unknown op, not a number)."""


class Calculation(BaseModel):
    op: Op
    a: Decimal
    b: Decimal
    result: Decimal
    formula: str


def _decimal(value: object) -> Decimal:
    try:
        number = Decimal(str(value).replace(",", ""))
    except InvalidOperation as exc:
        raise CalcError(f"{value!r} is not a number") from exc
    if not number.is_finite():
        raise CalcError(f"{value!r} is not a finite number")
    return number


def calculate(op: str, a: object, b: object) -> Calculation:
    x, y = _decimal(a), _decimal(b)
    if op == "pct_change":
        if x == 0:
            raise CalcError("pct_change from zero is undefined (the earlier figure is 0)")
        result = (y - x) / x * 100
    elif op == "ratio":
        if y == 0:
            raise CalcError("ratio with a zero denominator is undefined")
        result = x / y
    elif op == "difference":
        result = x - y
    else:
        raise CalcError(f"unknown op {op!r}; use pct_change, ratio or difference")
    result = result.quantize(PLACES).normalize()
    if result == 0:
        result = Decimal(0)  # "-0" and "0E-4" read badly
    formula = FORMULAS[op].format(a=_plain(x), b=_plain(y), result=_plain(result))
    return Calculation(op=op, a=x, b=y, result=result, formula=formula)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")
