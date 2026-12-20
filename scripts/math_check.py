#!/usr/bin/env python3
"""CLI tool for safe SymPy math verification in CogniTutor."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

# Ensure local package imports work even if invoked from outside scripts/.
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from math_verify import (
    AGENT_VERIFICATION_LABEL,
    DEFAULT_DIGITS,
    VALID_DOMAINS,
    CheckEqResult,
    EquivResult,
    EvalResult,
    MathCheckError,
    SolveEqResult,
    check_equation_root,
    check_equivalence,
    evaluate_expression,
    solve_equations,
)

logger = logging.getLogger("math_check")

_COMMANDS = frozenset({"eval", "equiv", "check-eq", "solve-eq"})
_BOOL_FLAGS = frozenset({"--json", "-v", "--verbose", "-h", "--help"})
_VALUE_FLAGS = frozenset({"--var", "--domain", "--digits"})


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _preprocess_argv(argv: list[str]) -> list[str]:
    """Isolate positional expressions after '--' so negative inputs like '-sqrt(3)' parse cleanly."""
    pre_cmd: list[str] = []
    cmd: str | None = None
    index = 0

    while index < len(argv):
        token = argv[index]
        if token in _VALUE_FLAGS and index + 1 < len(argv):
            pre_cmd.extend((token, argv[index + 1]))
            index += 2
            continue
        if token in _COMMANDS:
            cmd = token
            index += 1
            break
        pre_cmd.append(token)
        index += 1

    if cmd is None:
        return argv

    flags: list[str] = []
    positionals: list[str] = []
    while index < len(argv):
        token = argv[index]
        if token == "--":
            positionals.extend(argv[index + 1 :])
            break
        if token in _BOOL_FLAGS:
            flags.append(token)
        elif token in _VALUE_FLAGS:
            flags.append(token)
            if index + 1 < len(argv):
                flags.append(argv[index + 1])
                index += 1
        elif any(token.startswith(f"{name}=") for name in _VALUE_FLAGS):
            flags.append(token)
        elif token.startswith("--") and len(token) > 2:
            # Preserve unknown long options so argparse reports them as invalid flags.
            flags.append(token)
        else:
            positionals.append(token)
        index += 1

    result = [*pre_cmd, cmd, *flags]
    if positionals:
        result.append("--")
        result.extend(positionals)
    return result


def _build_common_parser(*, suppress_defaults: bool) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--domain",
        choices=VALID_DOMAINS,
        default=argparse.SUPPRESS if suppress_defaults else "real",
        help="Calculation domain: real (default) or complex.",
    )
    common.add_argument(
        "--digits",
        type=int,
        default=argparse.SUPPRESS if suppress_defaults else DEFAULT_DIGITS,
        help=f"Significant digits for non-terminating decimals (default: {DEFAULT_DIGITS}).",
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="Print structured JSON output.",
    )
    common.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="Enable debug logging.",
    )
    return common


def _parse_args(argv: list[str]) -> argparse.Namespace:
    # Keep separate common parser instances so subparser defaults never clobber top-level flags.
    root_common = _build_common_parser(suppress_defaults=False)
    sub_common = _build_common_parser(suppress_defaults=True)
    parser = argparse.ArgumentParser(
        description="Safe SymPy CLI verifier for expressions, equivalence, roots, and agent-only solving.",
        parents=[root_common],
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    eval_parser = subparsers.add_parser(
        "eval",
        parents=[sub_common],
        help="Safely evaluate a constant mathematical expression (exact and decimal).",
    )
    eval_parser.add_argument("expr", help="Mathematical expression to evaluate.")

    equiv_parser = subparsers.add_parser(
        "equiv",
        parents=[sub_common],
        help="Check algebraic equivalence of two expressions via simplified difference.",
    )
    equiv_parser.add_argument("expr1", help="First mathematical expression.")
    equiv_parser.add_argument("expr2", help="Second mathematical expression.")

    check_parser = subparsers.add_parser(
        "check-eq",
        parents=[sub_common],
        help="Check whether a value or expression satisfies an equation and its domain.",
    )
    check_parser.add_argument("equation", help="Equation containing '='.")
    check_parser.add_argument("value", help="Candidate value ('6') or assignment ('x=3; y=2').")
    check_parser.add_argument(
        "--var",
        default=None,
        help="Target variable name when checking a bare value on a multi-variable equation.",
    )

    solve_parser = subparsers.add_parser(
        "solve-eq",
        parents=[sub_common],
        help=f"Solve an equation or system ({AGENT_VERIFICATION_LABEL}).",
    )
    solve_parser.add_argument(
        "equations",
        nargs="+",
        help="One or more equations (separate multiple equations by spaces or ';').",
    )
    solve_parser.add_argument(
        "--var",
        action="append",
        default=None,
        help="Variable(s) to solve for (repeatable or comma-separated, e.g. --var x,y).",
    )

    return parser.parse_args(_preprocess_argv(argv))


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _print_eval_result(result: EvalResult, as_json: bool) -> None:
    if as_json:
        _print_json(asdict(result))
        return
    print(f"eval [{result.domain}]")
    print(f"  input:         {result.input_expr}")
    print(f"  exact:         {result.exact}")
    print(f"  latex:         {result.latex}")
    if result.decimal is not None:
        tag = "exact" if result.decimal_exact else "approx"
        print(f"  decimal:       {result.decimal} ({tag})")
    print(f"  decimal_exact: {str(result.decimal_exact).lower()}")
    print(f"  is_real:       {str(result.is_real).lower()}")


def _print_equiv_result(result: EquivResult, as_json: bool) -> None:
    if as_json:
        _print_json(asdict(result))
        return
    status = "true" if result.equivalent is True else ("false" if result.equivalent is False else "inconclusive")
    print(f"equiv [{result.domain}]")
    print(f"  expr1:           {result.expr1}")
    print(f"  expr2:           {result.expr2}")
    print(f"  equivalent:      {status}")
    print(f"  simplified_diff: {result.simplified_diff}")
    print(f"  method:          {result.method}")


def _print_check_eq_result(result: CheckEqResult, as_json: bool) -> None:
    if as_json:
        _print_json(asdict(result))
        return
    status = "true" if result.is_root is True else ("false" if result.is_root is False else "inconclusive")
    subs_str = ", ".join(f"{name} = {val}" for name, val in result.substitution.items())
    print(f"check-eq [{result.domain}]")
    print(f"  equation:     {result.equation}")
    print(f"  substitution: {subs_str}")
    print(f"  domain_valid: {str(result.domain_valid).lower()}")
    if result.domain_error:
        print(f"  domain_error: {result.domain_error}")
    if result.lhs_exact is not None:
        print(f"  lhs_exact:    {result.lhs_exact}")
    if result.rhs_exact is not None:
        print(f"  rhs_exact:    {result.rhs_exact}")
    if result.difference is not None:
        print(f"  difference:   {result.difference}")
    print(f"  is_root:      {status}")


def _print_solve_eq_result(result: SolveEqResult, as_json: bool) -> None:
    if as_json:
        _print_json(asdict(result))
        return
    print(f"solve-eq [{result.purpose}] [{result.domain}]")
    print("  warning: Только для самопроверки агента — не раскрывать ученику до его попытки.")
    print(f"  equations: {'; '.join(result.equations)}")
    print(f"  variables: {', '.join(result.variables)}")
    if result.solutions:
        print(f"  solutions ({len(result.solutions)}):")
        for idx, sol in enumerate(result.solutions, start=1):
            parts = []
            for var_name, data in sol.items():
                dec = data["decimal"]
                if dec is not None and dec != data["exact"]:
                    kind = "exact" if data["decimal_exact"] else "approx"
                    parts.append(f"{var_name} = {data['exact']} ({kind}: {dec})")
                else:
                    parts.append(f"{var_name} = {data['exact']}")
            print(f"    {idx}. " + ", ".join(parts))
    elif result.solution_set:
        print(f"  solution_set: {result.solution_set}")
    else:
        print("  solutions: none")
    if result.solution_set and result.solutions:
        print(f"  solution_set: {result.solution_set}")
    if result.note:
        print(f"  note: {result.note}")


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        if args.command == "eval":
            result = evaluate_expression(args.expr, domain=args.domain, digits=args.digits)
            _print_eval_result(result, args.json)
        elif args.command == "equiv":
            result = check_equivalence(args.expr1, args.expr2, domain=args.domain)
            _print_equiv_result(result, args.json)
        elif args.command == "check-eq":
            result = check_equation_root(
                args.equation,
                args.value,
                var_name=args.var,
                domain=args.domain,
                digits=args.digits,
            )
            _print_check_eq_result(result, args.json)
        elif args.command == "solve-eq":
            result = solve_equations(
                args.equations,
                var_names=args.var,
                domain=args.domain,
                digits=args.digits,
            )
            _print_solve_eq_result(result, args.json)
        else:
            raise MathCheckError(f"Unknown command: {args.command!r}")
    except (MathCheckError, ValueError, ArithmeticError, OverflowError) as exc:
        logger.error("%s", exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
