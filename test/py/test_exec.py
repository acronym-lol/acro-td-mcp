"""td_execute's code runner: one namespace, notebook-style results, tracebacks that start at the code."""

import unittest

import support  # noqa: F401  (puts scripts/ on the path)
import acromcp_core as core


class RunCode(unittest.TestCase):
    def test_a_lone_expression_is_evaluated(self):
        self.assertEqual(core.run_code('1 + 1', {}), ('eval', 2))

    def test_statements_return_the_last_expression(self):
        self.assertEqual(core.run_code('x = 2\nx * 21', {}), ('exec', 42))

    def test_statements_without_a_final_expression_return_none(self):
        ns = {}
        self.assertEqual(core.run_code('x = 2\ny = x + 1', ns), ('exec', None))
        self.assertEqual(ns['y'], 3)

    def test_comprehensions_see_top_level_names(self):
        # Before Phase 1, exec ran with separate globals and locals, so this was a NameError
        code = 'n = 3\nsquares = [i * n for i in range(n)]\nsquares'
        self.assertEqual(core.run_code(code, {}), ('exec', [0, 3, 6]))

    def test_functions_see_top_level_names(self):
        code = 'base = 10\ndef add(v):\n    return base + v\nadd(5)'
        self.assertEqual(core.run_code(code, {}), ('exec', 15))

    def test_names_from_the_namespace_are_visible(self):
        self.assertEqual(core.run_code('me + 1', {'me': 41}), ('eval', 42))

    def test_a_final_call_runs_once(self):
        calls = []
        core.run_code('x = 1\nf(x)', {'f': calls.append})
        self.assertEqual(calls, [1])

    def test_a_syntax_error_propagates(self):
        with self.assertRaises(SyntaxError):
            core.run_code('x = = 1', {})


class UserTraceback(unittest.TestCase):
    def failure(self, code):
        try:
            core.run_code(code, {})
        except Exception as e:
            return core.user_traceback(e)
        self.fail('no exception')

    def test_starts_at_the_code_and_quotes_its_line(self):
        tb = self.failure('a = 1\nb = a / 0')
        self.assertIn('File "<td_execute>", line 2', tb)
        self.assertIn('b = a / 0', tb)
        self.assertTrue(tb.endswith('ZeroDivisionError: division by zero'), tb)
        self.assertNotIn('acromcp_core', tb)

    def test_shows_frames_inside_the_code(self):
        tb = self.failure('def f():\n    return missing\nf()')
        self.assertIn('in f', tb)
        self.assertIn("NameError: name 'missing' is not defined", tb)

    def test_a_syntax_error_shows_where(self):
        tb = self.failure('x = = 1')
        self.assertIn('SyntaxError', tb)
        self.assertIn('<td_execute>', tb)
        self.assertNotIn('acromcp_core', tb)


if __name__ == '__main__':
    unittest.main()
