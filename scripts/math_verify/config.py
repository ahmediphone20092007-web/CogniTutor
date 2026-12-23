"""Configuration, safety limits, and allowed math symbols for math_check."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import sympy as sp

MAX_EXPR_LENGTH = 500
MAX_EQUATIONS = 10
MAX_AST_NODES = 300
MAX_AST_DEPTH = 50
MAX_EXPONENT_ABS = 1000
MAX_FACTORIAL_ARG = 1000
MAX_BINOMIAL_ARG = 1000
MAX_DECIMAL_DENOM_DIGITS = 100

DEFAULT_DIGITS = 15
MIN_DIGITS = 1
MAX_DIGITS = 100

VALID_DOMAINS = ("real", "complex")
AGENT_VERIFICATION_LABEL = "agent-verification-only"

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
FORBIDDEN_IDENTIFIERS = frozenset(
    {
        "import",
        "lambda",
        "open",
        "exec",
        "eval",
        "compile",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "builtins",
        "breakpoint",
        "input",
        "type",
        "object",
        "dir",
        "help",
        "exit",
        "quit",
        "super",
        "classmethod",
        "staticmethod",
        "property",
    }
)


class MathCheckError(ValueError):
    """Raised when math input fails validation, safety checks, or domain requirements."""


ALLOWED_CONSTANTS: dict[str, sp.Expr] = {
    "pi": sp.pi,
    "E": sp.E,
    "e": sp.E,
    "I": sp.I,
    "oo": sp.oo,
    "inf": sp.oo,
}

FunctionBuilder = Callable[[list[sp.Expr], str], sp.Expr]


def _build_cbrt(args: list[sp.Expr], domain: str) -> sp.Expr:
    return sp.real_root(args[0], 3) if domain == "real" else sp.cbrt(args[0])


def _build_root(args: list[sp.Expr], domain: str) -> sp.Expr:
    radicand, degree = args
    if (
        domain == "real"
        and degree.is_integer is True
        and degree.is_positive is True
        and degree.is_odd is True
    ):
        return sp.real_root(radicand, degree)
    return sp.root(radicand, degree)


def validate_factorial_arg(arg: sp.Expr) -> None:
    """Guard against factorial DoS at parse time and after variable substitution."""
    if arg.is_number:
        if arg.is_integer is not True:
            raise MathCheckError(f"factorial argument must be a non-negative integer, got {arg}.")
        val = int(arg)
        if val < 0 or val > MAX_FACTORIAL_ARG:
            raise MathCheckError(
                f"factorial argument {val} is outside allowed range [0, {MAX_FACTORIAL_ARG}]."
            )


def _check_real_magnitude(arg: sp.Expr, limit: int, label: str) -> None:
    if not arg.is_number:
        return
    if isinstance(arg, sp.Integer):
        if abs(int(arg)) > limit:
            raise MathCheckError(f"{label} magnitude exceeds safety limit ({limit}).")
        return
    if arg.is_real is True:
        try:
            approx = arg.evalf(20)
            if approx.is_number and abs(float(approx)) > limit:
                raise MathCheckError(f"{label} magnitude exceeds safety limit ({limit}).")
        except (TypeError, ValueError, OverflowError) as exc:
            raise MathCheckError(f"{label} is too large or invalid: {arg}.") from exc


def validate_binomial_args(n_arg: sp.Expr, k_arg: sp.Expr) -> None:
    """Guard against huge binomial evaluations at parse time and after substitution."""
    _check_real_magnitude(n_arg, MAX_BINOMIAL_ARG, "binomial first argument")
    _check_real_magnitude(k_arg, MAX_BINOMIAL_ARG, "binomial second argument")


def _build_factorial(args: list[sp.Expr], _domain: str) -> sp.Expr:
    arg = args[0]
    validate_factorial_arg(arg)
    return sp.factorial(arg)


def _build_binomial(args: list[sp.Expr], _domain: str) -> sp.Expr:
    n_arg, k_arg = args
    validate_binomial_args(n_arg, k_arg)
    return sp.binomial(n_arg, k_arg)


def _build_rational(args: list[sp.Expr], _domain: str) -> sp.Expr:
    numerator, denominator = args
    if numerator.is_integer is not True or denominator.is_integer is not True:
        raise MathCheckError("Rational(p, q) requires integer arguments.")
    if int(denominator) == 0:
        raise MathCheckError("Rational denominator cannot be zero.")
    return sp.Rational(int(numerator), int(denominator))


def _simple(func: Any) -> FunctionBuilder:
    def _builder(args: list[sp.Expr], _domain: str) -> sp.Expr:
        return func(*args)

    return _builder


def _log_base(base: int) -> FunctionBuilder:
    def _builder(args: list[sp.Expr], _domain: str) -> sp.Expr:
        return sp.log(args[0], base)

    return _builder


# Maps allowed function names to (builder, min_args, max_args). max_args=None means variadic.
ALLOWED_FUNCTIONS: dict[str, tuple[FunctionBuilder, int, int | None]] = {
    "sqrt": (_simple(sp.sqrt), 1, 1),
    "cbrt": (_build_cbrt, 1, 1),
    "root": (_build_root, 2, 2),
    "exp": (_simple(sp.exp), 1, 1),
    "ln": (_simple(sp.log), 1, 1),
    "log": (_simple(sp.log), 1, 2),
    "log10": (_log_base(10), 1, 1),
    "lg": (_log_base(10), 1, 1),
    "log2": (_log_base(2), 1, 1),
    "sin": (_simple(sp.sin), 1, 1),
    "cos": (_simple(sp.cos), 1, 1),
    "tan": (_simple(sp.tan), 1, 1),
    "tg": (_simple(sp.tan), 1, 1),
    "cot": (_simple(sp.cot), 1, 1),
    "ctg": (_simple(sp.cot), 1, 1),
    "sec": (_simple(sp.sec), 1, 1),
    "csc": (_simple(sp.csc), 1, 1),
    "asin": (_simple(sp.asin), 1, 1),
    "arcsin": (_simple(sp.asin), 1, 1),
    "acos": (_simple(sp.acos), 1, 1),
    "arccos": (_simple(sp.acos), 1, 1),
    "atan": (_simple(sp.atan), 1, 1),
    "arctan": (_simple(sp.atan), 1, 1),
    "arctg": (_simple(sp.atan), 1, 1),
    "acot": (_simple(sp.acot), 1, 1),
    "arccot": (_simple(sp.acot), 1, 1),
    "arcctg": (_simple(sp.acot), 1, 1),
    "sinh": (_simple(sp.sinh), 1, 1),
    "cosh": (_simple(sp.cosh), 1, 1),
    "tanh": (_simple(sp.tanh), 1, 1),
    "abs": (_simple(sp.Abs), 1, 1),
    "Abs": (_simple(sp.Abs), 1, 1),
    "sign": (_simple(sp.sign), 1, 1),
    "floor": (_simple(sp.floor), 1, 1),
    "ceiling": (_simple(sp.ceiling), 1, 1),
    "ceil": (_simple(sp.ceiling), 1, 1),
    "factorial": (_build_factorial, 1, 1),
    "binomial": (_build_binomial, 2, 2),
    "gcd": (_simple(sp.gcd), 2, 2),
    "lcm": (_simple(sp.lcm), 2, 2),
    "Min": (_simple(sp.Min), 2, None),
    "Max": (_simple(sp.Max), 2, None),
    "Rational": (_build_rational, 2, 2),
}
