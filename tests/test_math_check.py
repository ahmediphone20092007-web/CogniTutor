"""Tests for scripts/math_check.py and scripts/math_verify/."""

from __future__ import annotations

import json
import unittest

from tests.helpers import ensure_scripts_on_path, run_script

ensure_scripts_on_path()

from math_verify import (  # noqa: E402
    AGENT_VERIFICATION_LABEL,
    MathCheckError,
    check_equation_root,
    check_equivalence,
    evaluate_expression,
    solve_equations,
)


class MathCheckTests(unittest.TestCase):
    def test_standard_eval_equiv_check_eq_and_solve_eq(self) -> None:
        eval_res = evaluate_expression("(7/2 - 38/25) / (11/10)")
        self.assertEqual(eval_res.exact, "9/5")
        self.assertEqual(eval_res.decimal, "1.8")
        self.assertTrue(eval_res.decimal_exact)

        equiv_res = check_equivalence("sqrt(21 - 4*sqrt(17))", "sqrt(17) - 2")
        self.assertIs(equiv_res.equivalent, True)

        root_res = check_equation_root("sqrt(2*x) + sqrt(3) = sqrt(27)", "6")
        self.assertIs(root_res.is_root, True)
        self.assertTrue(root_res.domain_valid)

        pole_res = check_equation_root("1/(x - 2) = 1/(x - 2)", "2")
        self.assertFalse(pole_res.domain_valid)
        self.assertIs(pole_res.is_root, False)

        solve_res = solve_equations(["x + y = 5; x - y = 1"], var_names=["x,y"])
        self.assertEqual(solve_res.purpose, AGENT_VERIFICATION_LABEL)
        self.assertEqual(len(solve_res.solutions), 1)
        self.assertEqual(solve_res.solutions[0]["x"]["exact"], "3")
        self.assertEqual(solve_res.solutions[0]["y"]["exact"], "2")

        cli_res = run_script("math_check.py", ["eval", "2 + 3", "--json"])
        self.assertEqual(cli_res.returncode, 0, cli_res.stderr)
        self.assertEqual(json.loads(cli_res.stdout)["exact"], "5")

    def test_blocks_injection_attempts(self) -> None:
        payloads = (
            "__import__('os').system('echo hi')",
            "__import__('os').system('echo pwned')",
            "__import__('os').system('id')",
            "__import__(os)",
            "open('README.md')",
            "eval('1+1')",
            "exec('x=1')",
            "lambda x: x",
            "(1).__class__",
            "(1).__class__.__mro__",
            "x.real",
            "eval",
            "open",
            "(" * 60 + "1" + ")" * 60,
            "1+" * 260 + "1",
        )
        for expr in payloads:
            with self.subTest(expr=expr):
                with self.assertRaises(MathCheckError):
                    evaluate_expression(expr)

        cli_res = run_script("math_check.py", ["eval", "__import__('os').system('id')"])
        self.assertEqual(cli_res.returncode, 1)
        cli_mro = run_script("math_check.py", ["eval", "(1).__class__.__mro__"])
        self.assertEqual(cli_mro.returncode, 1)

    def test_allows_whitelisted_functions_and_decimals(self) -> None:
        self.assertEqual(evaluate_expression(".5 + 1.25").exact, "7/4")
        self.assertEqual(evaluate_expression("sin(pi/6) + cos(0) + tan(0) + cot(pi/4)").exact, "5/2")
        self.assertEqual(evaluate_expression("asin(1/2) + acos(1/2) + atan(0)").exact, "pi/2")
        self.assertEqual(evaluate_expression("ln(E) + log(100, 10) + log(E) + Abs(-3)").exact, "7")
        self.assertEqual(evaluate_expression("factorial(5) + binomial(5, 2)").exact, "130")
        self.assertEqual(evaluate_expression("I**2", domain="complex").exact, "-1")
        self.assertEqual(evaluate_expression("exp(0)").exact, "1")
        self.assertEqual(evaluate_expression("oo", domain="real").exact, "oo")

    def test_blocks_direct_dos_limits(self) -> None:
        expressions = (
            "2**1001",
            "9**(9**9)",
            "factorial(1001)",
            "binomial(1001, 500)",
        )
        for expr in expressions:
            with self.subTest(expr=expr):
                with self.assertRaises(MathCheckError):
                    evaluate_expression(expr)

    def test_blocks_dos_limits_via_variable_substitution(self) -> None:
        cases = (
            ("2**x = 1", "1001"),
            ("factorial(x) = 1", "1001"),
            ("binomial(x, 2) = 1", "1001"),
        )
        for equation, value in cases:
            with self.subTest(equation=equation, value=value):
                with self.assertRaises(MathCheckError):
                    check_equation_root(equation, value)


if __name__ == "__main__":
    unittest.main()
