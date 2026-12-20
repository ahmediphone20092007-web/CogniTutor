"""Public interface for CogniTutor SymPy math verification package."""

from .config import (
    AGENT_VERIFICATION_LABEL,
    DEFAULT_DIGITS,
    VALID_DOMAINS,
    MathCheckError,
)
from .operations import (
    CheckEqResult,
    EquivResult,
    EvalResult,
    SolveEqResult,
    check_equation_root,
    check_equivalence,
    evaluate_expression,
    solve_equations,
)

__all__ = [
    "AGENT_VERIFICATION_LABEL",
    "DEFAULT_DIGITS",
    "VALID_DOMAINS",
    "MathCheckError",
    "EvalResult",
    "EquivResult",
    "CheckEqResult",
    "SolveEqResult",
    "evaluate_expression",
    "check_equivalence",
    "check_equation_root",
    "solve_equations",
]
