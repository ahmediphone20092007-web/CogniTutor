"""Safe AST-based mathematical expression and equation parser (no eval/sympify)."""

from __future__ import annotations

import ast
import io
import tokenize

import sympy as sp

from .config import (
    ALLOWED_CONSTANTS,
    ALLOWED_FUNCTIONS,
    FORBIDDEN_IDENTIFIERS,
    IDENTIFIER_PATTERN,
    MAX_AST_DEPTH,
    MAX_AST_NODES,
    MAX_EQUATIONS,
    MAX_EXPONENT_ABS,
    MAX_EXPR_LENGTH,
    VALID_DOMAINS,
    MathCheckError,
)

_UNICODE_TRANSLATION = str.maketrans(
    {
        "−": "-",
        "–": "-",
        "—": "-",
        "×": "*",
        "·": "*",
        "⋅": "*",
        "÷": "/",
    }
)

_FORBIDDEN_CHARS = frozenset("'\"`[]{}\\@#$%&|~?!:;=<>")
_COMPARISON_TOKENS = ("==", "!=", "<=", ">=", "<", ">")
_IGNORED_TOKEN_TYPES = frozenset(
    {
        tokenize.ENDMARKER,
        tokenize.NEWLINE,
        tokenize.NL,
        tokenize.ENCODING,
        tokenize.INDENT,
        tokenize.DEDENT,
    }
)


def validate_domain(domain: str) -> str:
    """Validate calculation domain name."""
    if domain not in VALID_DOMAINS:
        raise MathCheckError(f"Unsupported domain {domain!r}; expected one of {VALID_DOMAINS}.")
    return domain


def validate_identifier(name: str, label: str = "variable") -> str:
    """Ensure symbol/variable names are safe single identifiers without dunders or builtins."""
    cleaned = name.strip()
    if (
        not IDENTIFIER_PATTERN.match(cleaned)
        or "__" in cleaned
        or cleaned in FORBIDDEN_IDENTIFIERS
    ):
        raise MathCheckError(f"Invalid {label} name: {name!r}.")
    return cleaned


def _check_base_text(raw: str, *, allow_equals: bool) -> str:
    if not isinstance(raw, str):
        raise MathCheckError("Mathematical input must be a string.")
    if not raw.strip():
        raise MathCheckError("Mathematical input cannot be empty.")
    if len(raw) > MAX_EXPR_LENGTH:
        raise MathCheckError(
            f"Input length {len(raw)} exceeds maximum allowed {MAX_EXPR_LENGTH} characters."
        )
    if "__" in raw:
        raise MathCheckError("Dunder attributes ('__') are not allowed in mathematical input.")
    for char in raw:
        code = ord(char)
        if code < 32 or code == 127:
            raise MathCheckError("Control characters are not allowed in mathematical input.")
    normalized = raw.translate(_UNICODE_TRANSLATION).replace("π", "pi").replace("^", "**")
    forbidden = _FORBIDDEN_CHARS - {"="} if allow_equals else _FORBIDDEN_CHARS
    for char in normalized:
        if char in forbidden:
            raise MathCheckError(f"Forbidden character {char!r} in mathematical input.")
    return normalized


def _sanitize_raw_text(raw: str) -> str:
    return _check_base_text(raw, allow_equals=False)


def _insert_implicit_multiplication(source: str) -> str:
    """Insert '*' for adjacent tokens like 2x, 4sqrt(17), (x-1)(x+1) without affecting func(x)."""
    tokens: list[tokenize.TokenInfo] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in _IGNORED_TOKEN_TYPES:
                continue
            if tok.type in (tokenize.ERRORTOKEN, tokenize.STRING, tokenize.COMMENT):
                raise MathCheckError(f"Invalid token {tok.string!r} in expression.")
            if tok.type == tokenize.OP and tok.string == ".":
                raise MathCheckError("Attribute access '.' is not allowed in mathematical expressions.")
            tokens.append(tok)
    except tokenize.TokenError as exc:
        raise MathCheckError(f"Malformed expression syntax: {exc}") from exc

    if not tokens:
        raise MathCheckError("Expression cannot be empty.")

    pieces: list[str] = []
    depth = 0
    max_depth = 0
    for index, tok in enumerate(tokens):
        if tok.type == tokenize.OP and tok.string == "(":
            depth += 1
            if depth > max_depth:
                max_depth = depth
                if max_depth > MAX_AST_DEPTH:
                    raise MathCheckError(
                        f"Expression nesting exceeds safety limit ({MAX_AST_DEPTH})."
                    )
        elif tok.type == tokenize.OP and tok.string == ")":
            depth -= 1
        if index > 0:
            prev = tokens[index - 1]
            prev_is_num = prev.type == tokenize.NUMBER
            prev_is_rparen = prev.type == tokenize.OP and prev.string == ")"
            cur_is_name = tok.type == tokenize.NAME
            cur_is_num = tok.type == tokenize.NUMBER
            cur_is_lparen = tok.type == tokenize.OP and tok.string == "("
            # Never insert '*' between NAME and '(' so function calls stay intact.
            if (prev_is_num and (cur_is_name or cur_is_lparen)) or (
                prev_is_rparen and (cur_is_name or cur_is_num or cur_is_lparen)
            ):
                pieces.append("*")
        pieces.append(tok.string)
    return " ".join(pieces)


def safe_pow(base: sp.Expr, exponent: sp.Expr) -> sp.Expr:
    """Guard against exponential DoS such as 9**(9**9) before evaluating powers."""
    if base not in (sp.Integer(0), sp.Integer(1), sp.Integer(-1)) and exponent.is_number:
        if isinstance(exponent, sp.Integer):
            if abs(int(exponent)) > MAX_EXPONENT_ABS:
                raise MathCheckError(
                    f"Exponent magnitude exceeds safety limit ({MAX_EXPONENT_ABS})."
                )
        elif exponent.is_real is True:
            try:
                approx = exponent.evalf(20)
                if approx.is_number and abs(float(approx)) > MAX_EXPONENT_ABS:
                    raise MathCheckError(
                        f"Exponent magnitude exceeds safety limit ({MAX_EXPONENT_ABS})."
                    )
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathCheckError(f"Exponent is too large or invalid: {exponent}.") from exc
    return base**exponent


def _parse_numeric_constant(node: ast.Constant, source: str) -> sp.Expr:
    if isinstance(node.value, bool):
        raise MathCheckError("Boolean literals are not allowed in mathematical expressions.")
    if isinstance(node.value, int):
        return sp.Integer(node.value)
    if isinstance(node.value, float):
        # Parse the exact source slice into Rational to avoid binary float drift (0.1 + 0.2 != 0.3).
        raw_literal = ast.get_source_segment(source, node)
        if not raw_literal:
            raise MathCheckError(f"Unable to read exact decimal literal for {node.value!r}.")
        try:
            return sp.Rational(raw_literal)
        except (ValueError, TypeError) as exc:
            raise MathCheckError(f"Invalid decimal literal: {raw_literal!r}.") from exc
    raise MathCheckError(f"Unsupported literal type: {type(node.value).__name__}.")


def _ast_to_sympy(
    node: ast.AST,
    *,
    source: str,
    domain: str,
    symbol_overrides: dict[str, sp.Symbol],
    symbol_cache: dict[str, sp.Symbol],
    depth: int = 0,
    node_count: list[int] | None = None,
) -> sp.Expr:
    if depth > MAX_AST_DEPTH:
        raise MathCheckError(f"Expression nesting exceeds safety limit ({MAX_AST_DEPTH}).")
    if node_count is None:
        node_count = [0]
    node_count[0] += 1
    if node_count[0] > MAX_AST_NODES:
        raise MathCheckError(f"Expression complexity exceeds safety limit ({MAX_AST_NODES} nodes).")

    next_depth = depth + 1
    if isinstance(node, ast.Expression):
        return _ast_to_sympy(
            node.body,
            source=source,
            domain=domain,
            symbol_overrides=symbol_overrides,
            symbol_cache=symbol_cache,
            depth=next_depth,
            node_count=node_count,
        )

    if isinstance(node, ast.Constant):
        return _parse_numeric_constant(node, source)

    if isinstance(node, ast.UnaryOp):
        operand = _ast_to_sympy(
            node.operand,
            source=source,
            domain=domain,
            symbol_overrides=symbol_overrides,
            symbol_cache=symbol_cache,
            depth=next_depth,
            node_count=node_count,
        )
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise MathCheckError(f"Unsupported unary operator: {type(node.op).__name__}.")

    if isinstance(node, ast.BinOp):
        left = _ast_to_sympy(
            node.left,
            source=source,
            domain=domain,
            symbol_overrides=symbol_overrides,
            symbol_cache=symbol_cache,
            depth=next_depth,
            node_count=node_count,
        )
        right = _ast_to_sympy(
            node.right,
            source=source,
            domain=domain,
            symbol_overrides=symbol_overrides,
            symbol_cache=symbol_cache,
            depth=next_depth,
            node_count=node_count,
        )
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            return safe_pow(left, right)
        raise MathCheckError(f"Unsupported binary operator: {type(node.op).__name__}.")

    if isinstance(node, ast.Name):
        name = validate_identifier(node.id, label="symbol")
        if name in symbol_overrides:
            return symbol_overrides[name]
        if name in ALLOWED_CONSTANTS:
            return ALLOWED_CONSTANTS[name]
        if name not in symbol_cache:
            symbol_cache[name] = sp.Symbol(name, real=(domain == "real"))
        return symbol_cache[name]

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise MathCheckError("Only direct calls to allowed math functions are permitted.")
        if node.keywords:
            raise MathCheckError("Keyword arguments are not permitted in math expressions.")
        func_name = validate_identifier(node.func.id, label="function")
        entry = ALLOWED_FUNCTIONS.get(func_name)
        if entry is None:
            raise MathCheckError(f"Function {func_name!r} is not allowed.")
        builder, min_args, max_args = entry
        if any(isinstance(arg, ast.Starred) for arg in node.args):
            raise MathCheckError("Starred arguments are not permitted in math expressions.")
        if len(node.args) < min_args or (max_args is not None and len(node.args) > max_args):
            bounds = f"{min_args}" if max_args == min_args else f"{min_args}..{max_args or '∞'}"
            raise MathCheckError(
                f"Function {func_name!r} expects {bounds} argument(s), got {len(node.args)}."
            )
        parsed_args = [
            _ast_to_sympy(
                arg,
                source=source,
                domain=domain,
                symbol_overrides=symbol_overrides,
                symbol_cache=symbol_cache,
                depth=next_depth,
                node_count=node_count,
            )
            for arg in node.args
        ]
        return builder(parsed_args, domain)

    raise MathCheckError(f"Disallowed syntax element: {type(node).__name__}.")


def parse_expression(
    raw: str,
    *,
    domain: str = "real",
    symbol_overrides: dict[str, sp.Symbol] | None = None,
    symbol_cache: dict[str, sp.Symbol] | None = None,
) -> sp.Expr:
    """Safely parse a mathematical expression string into a SymPy expression."""
    validate_domain(domain)
    sanitized = _sanitize_raw_text(raw)
    tokenized = _insert_implicit_multiplication(sanitized)
    try:
        tree = ast.parse(tokenized, mode="eval")
    except (SyntaxError, RecursionError) as exc:
        detail = exc.msg if isinstance(exc, SyntaxError) else "nesting too deep"
        raise MathCheckError(f"Syntax error in expression {raw!r}: {detail}") from exc

    cache = symbol_cache if symbol_cache is not None else {}
    overrides = symbol_overrides if symbol_overrides is not None else {}
    return _ast_to_sympy(
        tree,
        source=tokenized,
        domain=domain,
        symbol_overrides=overrides,
        symbol_cache=cache,
    )


def _check_compound_input(raw: str, label: str) -> None:
    if not isinstance(raw, str):
        raise MathCheckError(f"{label} must be a string.")
    if len(raw) > MAX_EXPR_LENGTH * 2:
        raise MathCheckError(
            f"{label} length {len(raw)} exceeds maximum allowed {MAX_EXPR_LENGTH * 2} characters."
        )
    if "__" in raw:
        raise MathCheckError(f"Dunder attributes ('__') are not allowed in {label}.")
    for char in raw:
        code = ord(char)
        if code < 32 or code == 127:
            raise MathCheckError(f"Control characters are not allowed in {label}.")


def parse_equation(
    raw: str,
    *,
    domain: str = "real",
    symbol_overrides: dict[str, sp.Symbol] | None = None,
    symbol_cache: dict[str, sp.Symbol] | None = None,
) -> tuple[sp.Expr, sp.Expr]:
    """Parse an equation containing exactly one '=' into unsimplified (lhs, rhs)."""
    validate_domain(domain)
    _check_compound_input(raw, "Equation input")
    if any(token in raw for token in _COMPARISON_TOKENS):
        raise MathCheckError(f"Only single '=' equations are supported, got {raw!r}.")
    parts = raw.split("=")
    if len(parts) != 2:
        raise MathCheckError(f"Equation must contain exactly one '=', got {raw!r}.")
    lhs_raw, rhs_raw = parts[0].strip(), parts[1].strip()
    if not lhs_raw or not rhs_raw:
        raise MathCheckError(f"Both sides of equation must be non-empty: {raw!r}.")

    cache = symbol_cache if symbol_cache is not None else {}
    lhs = parse_expression(lhs_raw, domain=domain, symbol_overrides=symbol_overrides, symbol_cache=cache)
    rhs = parse_expression(rhs_raw, domain=domain, symbol_overrides=symbol_overrides, symbol_cache=cache)
    return lhs, rhs


def split_equation_inputs(raw_items: list[str]) -> list[str]:
    """Split equation arguments on ';' and enforce MAX_EQUATIONS."""
    equations: list[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            raise MathCheckError("Equation argument must be a string.")
        for part in item.split(";"):
            cleaned = part.strip()
            if cleaned:
                equations.append(cleaned)
    if not equations:
        raise MathCheckError("At least one equation is required.")
    if len(equations) > MAX_EQUATIONS:
        raise MathCheckError(
            f"Too many equations ({len(equations)}); maximum allowed is {MAX_EQUATIONS}."
        )
    return equations


def parse_var_specs(var_args: list[str] | None) -> list[str]:
    """Parse --var flags supporting repeated flags and comma-separated names."""
    if not var_args:
        return []
    seen: set[str] = set()
    names: list[str] = []
    for raw in var_args:
        for part in raw.split(","):
            if not part.strip():
                continue
            name = validate_identifier(part, label="variable")
            if name not in seen:
                seen.add(name)
                names.append(name)
    return names


def _split_top_level_commas(text: str) -> list[str]:
    """Split a string on commas at parenthesis depth 0 so calls like Min(1, 2) stay intact."""
    parts: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise MathCheckError(f"Unbalanced closing parenthesis in {text!r}.")
        elif char == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    if depth != 0:
        raise MathCheckError(f"Unbalanced opening parenthesis in {text!r}.")
    parts.append(text[start:].strip())
    return parts


def _split_substitution_items(raw: str) -> list[str]:
    if not isinstance(raw, str) or not raw.strip():
        raise MathCheckError("Substitution value cannot be empty.")
    semi_parts = [item.strip() for item in raw.split(";") if item.strip()]
    if len(semi_parts) > 1:
        return semi_parts
    comma_parts = _split_top_level_commas(raw.strip())
    if len(comma_parts) > 1 and all("=" in part for part in comma_parts):
        return comma_parts
    return [raw.strip()]


def parse_substitution_input(
    raw: str,
    *,
    default_var: str | None,
    domain: str,
    symbol_cache: dict[str, sp.Symbol],
) -> dict[str, sp.Expr]:
    """Parse bare candidate values ('6') or explicit assignments ('x=3; y=2' / 'x=3, y=2')."""
    validate_domain(domain)
    _check_compound_input(raw, "Substitution input")
    items = _split_substitution_items(raw)
    if len(items) == 1 and "=" not in items[0]:
        if default_var is None:
            raise MathCheckError(
                "Equation has multiple variables; pass assignments like 'x=3; y=2' or specify --var."
            )
        var_name = validate_identifier(default_var, label="variable")
        expr = parse_expression(items[0], domain=domain, symbol_cache=symbol_cache)
        return {var_name: expr}

    result: dict[str, sp.Expr] = {}
    for item in items:
        if any(token in item for token in _COMPARISON_TOKENS):
            raise MathCheckError(f"Invalid assignment syntax: {item!r}.")
        pieces = item.split("=")
        if len(pieces) != 2:
            raise MathCheckError(f"Expected assignment 'var=value', got {item!r}.")
        var_name = validate_identifier(pieces[0], label="variable")
        if var_name in result:
            raise MathCheckError(f"Duplicate assignment for variable {var_name!r}.")
        result[var_name] = parse_expression(pieces[1], domain=domain, symbol_cache=symbol_cache)
    return result
