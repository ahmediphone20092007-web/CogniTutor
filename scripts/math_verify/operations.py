"""Core symbolic evaluation, equivalence, root-checking, and solving operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import sympy as sp

from .config import (
    AGENT_VERIFICATION_LABEL,
    DEFAULT_DIGITS,
    MAX_DECIMAL_DENOM_DIGITS,
    MAX_DIGITS,
    MIN_DIGITS,
    MathCheckError,
    validate_binomial_args,
    validate_factorial_arg,
)
from .parser import (
    parse_equation,
    parse_expression,
    parse_substitution_input,
    parse_var_specs,
    safe_pow,
    split_equation_inputs,
    validate_domain,
)

_UNDEFINED_ATOMS = (sp.nan, sp.zoo, sp.oo, -sp.oo)
_IMAG_ZERO_TOL = 1e-12


@dataclass(frozen=True)
class EvalResult:
    """Result of evaluating a constant mathematical expression."""

    input_expr: str
    exact: str
    latex: str
    decimal: str | None
    decimal_exact: bool
    is_real: bool
    domain: str


@dataclass(frozen=True)
class EquivResult:
    """Result of checking algebraic equivalence between two expressions."""

    expr1: str
    expr2: str
    equivalent: bool | None
    inconclusive: bool
    simplified_diff: str
    method: str
    domain: str


@dataclass(frozen=True)
class CheckEqResult:
    """Result of testing whether a candidate value satisfies an equation and its domain."""

    equation: str
    candidate: str
    substitution: dict[str, str]
    is_root: bool | None
    domain_valid: bool
    domain_error: str | None
    lhs_exact: str | None
    rhs_exact: str | None
    difference: str | None
    domain: str


@dataclass(frozen=True)
class SolveEqResult:
    """Agent-only verified solution output for an equation or system."""

    purpose: str
    equations: list[str]
    variables: list[str]
    domain: str
    solutions: list[dict[str, dict[str, Any]]]
    solution_set: str | None
    filtered_out_count: int
    note: str | None


def _validate_digits(digits: int) -> int:
    if not (MIN_DIGITS <= digits <= MAX_DIGITS):
        raise MathCheckError(f"Precision --digits must be between {MIN_DIGITS} and {MAX_DIGITS}.")
    return digits


def _try_sqrtdenest(expr: sp.Expr) -> sp.Expr:
    try:
        return sp.sqrtdenest(expr)
    except (ValueError, TypeError, NotImplementedError):
        return expr


def _simplify_expr(expr: sp.Expr) -> sp.Expr:
    denested = _try_sqrtdenest(expr)
    simplified = sp.simplify(denested)
    # A second pass catches nested radicals exposed only after algebraic simplification.
    return _try_sqrtdenest(simplified)


def _format_terminating_decimal(numerator: int, denominator: int) -> str | None:
    """Return exact decimal string for reduced p/q whose denominator is 2^a * 5^b."""
    if denominator <= 0:
        return None
    if len(str(denominator)) > MAX_DECIMAL_DENOM_DIGITS:
        return None

    rem = denominator
    twos = 0
    fives = 0
    while rem % 2 == 0:
        rem //= 2
        twos += 1
    while rem % 5 == 0:
        rem //= 5
        fives += 1
    if rem != 1:
        return None

    scale = max(twos, fives)
    if scale > MAX_DECIMAL_DENOM_DIGITS:
        return None
    if scale == 0:
        return str(numerator)

    sign = "-" if numerator < 0 else ""
    scaled = abs(numerator) * (2 ** (scale - twos)) * (5 ** (scale - fives))
    digits_text = str(scaled).rjust(scale + 1, "0")
    whole, frac = digits_text[:-scale], digits_text[-scale:].rstrip("0")
    return f"{sign}{whole}" if not frac else f"{sign}{whole}.{frac}"


def _format_decimal(expr: sp.Expr, digits: int) -> tuple[str | None, bool]:
    if expr.free_symbols:
        return None, False
    if isinstance(expr, sp.Integer):
        return str(expr), True
    if isinstance(expr, sp.Rational):
        exact_dec = _format_terminating_decimal(int(expr.p), int(expr.q))
        if exact_dec is not None:
            return exact_dec, True

    approx = expr.evalf(digits)
    if approx.is_real is True:
        text = format(approx, f".{digits}g")
        return text, False
    return str(approx), False


def _is_non_real_value(value: sp.Expr) -> bool:
    if value.is_real is False:
        return True
    if value.is_number:
        im_part = sp.im(_try_sqrtdenest(value)).evalf(30)
        if im_part.is_number:
            try:
                return abs(float(im_part)) > _IMAG_ZERO_TOL
            except (TypeError, ValueError, OverflowError):
                return False
    return False


def _eval_node_with_domain_check(
    node: sp.Expr,
    subs_map: dict[sp.Symbol, sp.Expr],
    domain: str,
) -> tuple[sp.Expr | None, str | None]:
    """Evaluate bottom-up on an unsimplified expression so poles/domain violations are never cancelled."""
    if isinstance(node, sp.Symbol):
        val = subs_map.get(node, node)
        if val in _UNDEFINED_ATOMS:
            return None, f"Undefined substitution value for {node}."
        if domain == "real" and _is_non_real_value(val):
            return None, f"Non-real value for {node} in real domain: {val}."
        return val, None

    if not node.args:
        return node, None

    eval_args: list[sp.Expr] = []
    for arg in node.args:
        arg_val, err = _eval_node_with_domain_check(arg, subs_map, domain)
        if err is not None or arg_val is None:
            return None, err
        eval_args.append(arg_val)

    if isinstance(node, sp.Pow):
        base_val, exp_val = eval_args
        if exp_val.is_number and exp_val.is_real is True and exp_val.is_negative is True:
            is_zero = base_val.equals(0)
            if is_zero is True:
                return None, f"Division by zero in {node}."
        val = safe_pow(base_val, exp_val)
    elif node.func == sp.factorial:
        validate_factorial_arg(eval_args[0])
        val = sp.factorial(eval_args[0])
    elif node.func == sp.binomial:
        validate_binomial_args(eval_args[0], eval_args[1])
        val = sp.binomial(*eval_args)
    elif node.func == sp.log:
        arg_val = eval_args[0]
        if domain == "real" and arg_val.is_number:
            arg_num = _try_sqrtdenest(arg_val)
            if arg_num.is_real is False or arg_num.is_nonpositive is True:
                return None, f"Logarithm argument must be positive in real domain: {node} -> {arg_val}."
        if len(eval_args) == 2 and domain == "real" and eval_args[1].is_number:
            base_val = _try_sqrtdenest(eval_args[1])
            if (
                base_val.is_real is False
                or base_val.is_nonpositive is True
                or base_val.equals(1) is True
            ):
                return None, f"Logarithm base must be positive and != 1 in real domain: {node}."
        val = node.func(*eval_args)
    else:
        val = node.func(*eval_args)

    if val in _UNDEFINED_ATOMS:
        return None, f"Expression {node} is undefined at the given point ({val})."
    if domain == "real" and _is_non_real_value(val):
        return None, f"Non-real value in real domain: {node} evaluates to {val}."
    return val, None


def _check_domain_at_substitution(
    expr: sp.Expr,
    subs_map: dict[sp.Symbol, sp.Expr],
    domain: str,
) -> tuple[sp.Expr | None, str | None]:
    return _eval_node_with_domain_check(expr, subs_map, domain)


def _expressions_equivalent(e1: sp.Expr, e2: sp.Expr) -> tuple[bool | None, sp.Expr, str]:
    """Compare two SymPy expressions via staged algebraic simplification."""
    raw_diff = _try_sqrtdenest(e1) - _try_sqrtdenest(e2)
    if raw_diff == 0:
        return True, sp.Integer(0), "direct"

    strategies = (
        ("expand", sp.expand),
        ("cancel", sp.cancel),
        ("trigsimp", sp.trigsimp),
        ("radsimp", sp.radsimp),
        ("logcombine", lambda expr: sp.logcombine(expr, force=False)),
        ("simplify", sp.simplify),
    )

    current = raw_diff
    for name, transform in strategies:
        try:
            candidate = _try_sqrtdenest(transform(raw_diff))
        except (ValueError, TypeError, NotImplementedError):
            continue
        if candidate == 0:
            return True, sp.Integer(0), name
        current = candidate

    # Final symbolic check (handles nested radicals, Abs relations, and constant identities).
    try:
        eq_zero = current.equals(0)
    except (ValueError, TypeError, NotImplementedError):
        eq_zero = None

    if eq_zero is True:
        return True, sp.Integer(0), "equals"
    if eq_zero is False:
        return False, _try_sqrtdenest(current), "equals"

    if not current.free_symbols:
        try:
            approx = current.evalf(50)
            if approx.is_number and abs(complex(approx)) > 1e-35:
                return False, _try_sqrtdenest(current), "numeric_refutation"
        except (TypeError, ValueError, OverflowError):
            pass

    return None, _try_sqrtdenest(current), "inconclusive"


def evaluate_expression(
    raw_expr: str,
    *,
    domain: str = "real",
    digits: int = DEFAULT_DIGITS,
) -> EvalResult:
    """Safely evaluate a constant expression into exact and decimal forms."""
    validate_domain(domain)
    precision = _validate_digits(digits)
    expr = parse_expression(raw_expr, domain=domain)
    if expr.free_symbols:
        names = ", ".join(sorted(sym.name for sym in expr.free_symbols))
        raise MathCheckError(
            f"Cannot evaluate expression with free variable(s): {names}. Use 'equiv' or 'solve-eq'."
        )

    checked_val, domain_err = _check_domain_at_substitution(expr, {}, domain)
    if domain_err is not None or checked_val is None:
        raise MathCheckError(domain_err or "Expression is undefined.")

    exact_val = _simplify_expr(checked_val)
    decimal_str, decimal_exact = _format_decimal(exact_val, precision)
    return EvalResult(
        input_expr=raw_expr,
        exact=str(exact_val),
        latex=sp.latex(exact_val),
        decimal=decimal_str,
        decimal_exact=decimal_exact,
        is_real=not _is_non_real_value(exact_val),
        domain=domain,
    )


def check_equivalence(
    raw_expr1: str,
    raw_expr2: str,
    *,
    domain: str = "real",
) -> EquivResult:
    """Check whether two expressions are algebraically equivalent in the target domain."""
    validate_domain(domain)
    symbol_cache: dict[str, sp.Symbol] = {}
    expr1 = parse_expression(raw_expr1, domain=domain, symbol_cache=symbol_cache)
    expr2 = parse_expression(raw_expr2, domain=domain, symbol_cache=symbol_cache)
    is_equiv, diff, method = _expressions_equivalent(expr1, expr2)
    return EquivResult(
        expr1=raw_expr1,
        expr2=raw_expr2,
        equivalent=is_equiv,
        inconclusive=(is_equiv is None),
        simplified_diff=str(diff),
        method=method,
        domain=domain,
    )


def check_equation_root(
    raw_eq: str,
    raw_value: str,
    *,
    var_name: str | None = None,
    domain: str = "real",
    digits: int = DEFAULT_DIGITS,
) -> CheckEqResult:
    """Check whether a value/expression satisfies an equation without cancelling poles."""
    validate_domain(domain)
    _validate_digits(digits)
    symbol_cache: dict[str, sp.Symbol] = {}
    lhs, rhs = parse_equation(raw_eq, domain=domain, symbol_cache=symbol_cache)
    eq_symbols = sorted(lhs.free_symbols | rhs.free_symbols, key=lambda sym: sym.name)

    default_var = var_name
    if default_var is None and len(eq_symbols) == 1:
        default_var = eq_symbols[0].name

    parsed_subs = parse_substitution_input(
        raw_value,
        default_var=default_var,
        domain=domain,
        symbol_cache=symbol_cache,
    )
    subs_map: dict[sp.Symbol, sp.Expr] = {}
    subs_display: dict[str, str] = {}
    for name, value in parsed_subs.items():
        if domain == "real" and _is_non_real_value(value):
            return CheckEqResult(
                equation=raw_eq,
                candidate=raw_value,
                substitution={name: str(value)},
                is_root=False,
                domain_valid=False,
                domain_error=f"Candidate value for {name} is non-real in real domain: {value}.",
                lhs_exact=None,
                rhs_exact=None,
                difference=None,
                domain=domain,
            )
        checked_sub, sub_err = _check_domain_at_substitution(value, {}, domain)
        if sub_err is not None or checked_sub is None:
            return CheckEqResult(
                equation=raw_eq,
                candidate=raw_value,
                substitution={name: str(value)},
                is_root=False,
                domain_valid=False,
                domain_error=sub_err or f"Candidate value for {name} is undefined.",
                lhs_exact=None,
                rhs_exact=None,
                difference=None,
                domain=domain,
            )
        sym = symbol_cache.get(name) or sp.Symbol(name, real=(domain == "real"))
        subs_map[sym] = _try_sqrtdenest(checked_sub)
        subs_display[name] = str(subs_map[sym])

    lhs_val, lhs_err = _check_domain_at_substitution(lhs, subs_map, domain)
    if lhs_err is not None or lhs_val is None:
        return CheckEqResult(
            equation=raw_eq,
            candidate=raw_value,
            substitution=subs_display,
            is_root=False,
            domain_valid=False,
            domain_error=f"LHS domain error: {lhs_err}",
            lhs_exact=None,
            rhs_exact=None,
            difference=None,
            domain=domain,
        )

    rhs_val, rhs_err = _check_domain_at_substitution(rhs, subs_map, domain)
    if rhs_err is not None or rhs_val is None:
        return CheckEqResult(
            equation=raw_eq,
            candidate=raw_value,
            substitution=subs_display,
            is_root=False,
            domain_valid=False,
            domain_error=f"RHS domain error: {rhs_err}",
            lhs_exact=str(_simplify_expr(lhs_val)),
            rhs_exact=None,
            difference=None,
            domain=domain,
        )

    lhs_exact = _simplify_expr(lhs_val)
    rhs_exact = _simplify_expr(rhs_val)
    is_root, diff, _method = _expressions_equivalent(lhs_val, rhs_val)
    return CheckEqResult(
        equation=raw_eq,
        candidate=raw_value,
        substitution=subs_display,
        is_root=is_root,
        domain_valid=True,
        domain_error=None,
        lhs_exact=str(lhs_exact),
        rhs_exact=str(rhs_exact),
        difference=str(diff),
        domain=domain,
    )


def _extract_finite_set_candidates(
    sol_set: sp.Set,
    target_sym: sp.Symbol,
) -> list[dict[sp.Symbol, sp.Expr]]:
    if isinstance(sol_set, sp.FiniteSet):
        return [{target_sym: elem} for elem in sol_set]
    if isinstance(sol_set, sp.Union):
        candidates: list[dict[sp.Symbol, sp.Expr]] = []
        for part in sol_set.args:
            if isinstance(part, sp.FiniteSet):
                candidates.extend({target_sym: elem} for elem in part)
        return candidates
    return []


def _collect_candidates_single_var(
    diff_expr: sp.Expr,
    target_sym: sp.Symbol,
    domain: str,
) -> tuple[list[dict[sp.Symbol, sp.Expr]], str | None]:
    """Gather candidate roots via solve, denested solve, solveset, and sqrt(x) substitution."""
    candidates: list[dict[sp.Symbol, sp.Expr]] = []
    set_repr: str | None = None

    raw_solve = sp.solve(diff_expr, target_sym, dict=True)
    if isinstance(raw_solve, list):
        candidates.extend(raw_solve)

    # Pre-denesting constant radicals helps SymPy solve nested-radical equations cleanly.
    denested_diff = _try_sqrtdenest(diff_expr)
    if denested_diff != diff_expr:
        denested_solve = sp.solve(denested_diff, target_sym, dict=True)
        if isinstance(denested_solve, list):
            candidates.extend(denested_solve)

    sol_domain = sp.S.Reals if domain == "real" else sp.S.Complexes
    try:
        sol_set = sp.solveset(denested_diff, target_sym, domain=sol_domain)
    except (ValueError, TypeError, NotImplementedError):
        sol_set = None

    if sol_set is not None:
        if isinstance(sol_set, sp.FiniteSet):
            candidates.extend(_extract_finite_set_candidates(sol_set, target_sym))
        elif sol_set is not sp.EmptySet and not isinstance(sol_set, sp.ConditionSet):
            set_repr = str(sol_set)
            candidates.extend(_extract_finite_set_candidates(sol_set, target_sym))

    # Handle equations involving Abs(sqrt(x) - c) where SymPy may miss roots without u = sqrt(x) >= 0.
    if domain == "real" and not candidates and target_sym.is_real is True:
        sqrt_term = sp.sqrt(target_sym)
        if denested_diff.has(sqrt_term):
            u_sym = sp.Symbol("_u_nonneg", real=True, nonnegative=True)
            replaced = denested_diff.subs(sqrt_term, u_sym)
            if not replaced.has(target_sym):
                try:
                    u_set = sp.solveset(replaced, u_sym, domain=sp.Interval(0, sp.oo))
                    for item in _extract_finite_set_candidates(u_set, u_sym):
                        u_val = item[u_sym]
                        if u_val.is_nonnegative is True:
                            candidates.append({target_sym: sp.expand(u_val**2)})
                except (ValueError, TypeError, NotImplementedError):
                    pass
                for item in sp.solve(replaced, u_sym, dict=True):
                    if u_sym in item:
                        u_val = _try_sqrtdenest(item[u_sym])
                        if u_val.is_real is True and u_val.is_nonnegative is True:
                            candidates.append({target_sym: sp.expand(u_val**2)})

    return candidates, set_repr


def _deduplicate_solutions(
    verified: list[dict[sp.Symbol, sp.Expr]],
    target_syms: list[sp.Symbol],
) -> list[dict[sp.Symbol, sp.Expr]]:
    unique: list[dict[sp.Symbol, sp.Expr]] = []
    for sol in verified:
        is_dup = False
        for existing in unique:
            if set(sol.keys()) != set(existing.keys()):
                continue
            if all(
                _expressions_equivalent(sol[sym], existing[sym])[0] is True
                for sym in sol
            ):
                is_dup = True
                break
        if not is_dup:
            unique.append(sol)

    def _sort_key(sol: dict[sp.Symbol, sp.Expr]) -> tuple[str, ...]:
        parts: list[str] = []
        for sym in target_syms:
            val = sol.get(sym)
            parts.append(str(val) if val is not None else "")
        return tuple(parts)

    unique.sort(key=_sort_key)
    return unique


def solve_equations(
    raw_equations: list[str],
    *,
    var_names: list[str] | None = None,
    domain: str = "real",
    digits: int = DEFAULT_DIGITS,
) -> SolveEqResult:
    """Solve an equation or system strictly for agent self-verification, filtering extraneous roots."""
    validate_domain(domain)
    precision = _validate_digits(digits)
    eq_strings = split_equation_inputs(raw_equations)
    symbol_cache: dict[str, sp.Symbol] = {}
    parsed_eqs = [parse_equation(raw, domain=domain, symbol_cache=symbol_cache) for raw in eq_strings]

    all_symbols: dict[str, sp.Symbol] = {}
    for lhs, rhs in parsed_eqs:
        for sym in lhs.free_symbols | rhs.free_symbols:
            all_symbols[sym.name] = sym

    requested_vars = parse_var_specs(var_names)
    if requested_vars:
        target_syms = [
            all_symbols.get(name) or symbol_cache.get(name) or sp.Symbol(name, real=(domain == "real"))
            for name in requested_vars
        ]
    else:
        target_syms = [all_symbols[name] for name in sorted(all_symbols)]

    if not target_syms:
        raise MathCheckError("Equations contain no variables to solve for.")

    candidates: list[dict[sp.Symbol, sp.Expr]] = []
    solution_set: str | None = None
    note: str | None = None

    if len(parsed_eqs) == 1 and len(target_syms) == 1:
        lhs, rhs = parsed_eqs[0]
        candidates, solution_set = _collect_candidates_single_var(lhs - rhs, target_syms[0], domain)
    else:
        diffs = [_try_sqrtdenest(lhs - rhs) for lhs, rhs in parsed_eqs]
        raw_solutions = sp.solve(diffs, target_syms, dict=True)
        if isinstance(raw_solutions, list):
            candidates.extend(raw_solutions)

    verified: list[dict[sp.Symbol, sp.Expr]] = []
    filtered_out = 0
    for candidate in candidates:
        if not candidate:
            continue
        cleaned_candidate = {sym: _simplify_expr(val) for sym, val in candidate.items()}

        if domain == "real" and any(_is_non_real_value(val) for val in cleaned_candidate.values()):
            filtered_out += 1
            continue

        all_valid = True
        for lhs, rhs in parsed_eqs:
            lhs_val, lhs_err = _check_domain_at_substitution(lhs, cleaned_candidate, domain)
            rhs_val, rhs_err = _check_domain_at_substitution(rhs, cleaned_candidate, domain)
            if lhs_err is not None or rhs_err is not None or lhs_val is None or rhs_val is None:
                all_valid = False
                break
            equiv, _diff, _method = _expressions_equivalent(lhs_val, rhs_val)
            if equiv is not True:
                all_valid = False
                break
        if all_valid:
            verified.append(cleaned_candidate)
        else:
            filtered_out += 1

    unique_solutions = _deduplicate_solutions(verified, target_syms)
    formatted_solutions: list[dict[str, dict[str, Any]]] = []
    for sol in unique_solutions:
        entry: dict[str, dict[str, Any]] = {}
        for sym, val in sorted(sol.items(), key=lambda pair: pair[0].name):
            dec_val, dec_exact = _format_decimal(val, precision)
            entry[sym.name] = {
                "exact": str(val),
                "latex": sp.latex(val),
                "decimal": dec_val,
                "decimal_exact": dec_exact,
            }
        formatted_solutions.append(entry)

    if not formatted_solutions and solution_set is not None:
        note = "Symbolic solution set returned (infinite or parametric family)."
    elif filtered_out > 0:
        note = f"Filtered out {filtered_out} extraneous or out-of-domain candidate(s)."

    return SolveEqResult(
        purpose=AGENT_VERIFICATION_LABEL,
        equations=eq_strings,
        variables=[sym.name for sym in target_syms],
        domain=domain,
        solutions=formatted_solutions,
        solution_set=solution_set,
        filtered_out_count=filtered_out,
        note=note,
    )
