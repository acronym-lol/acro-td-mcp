"""Undo blocks, and the helpers that shape td_op and td_errors replies."""

import unittest

import support  # noqa: F401
import acromcp_core as core


class FakeUndo:
    def __init__(self, fail_start=False):
        self.calls = []
        self.fail_start = fail_start

    def startBlock(self, name):
        if self.fail_start:
            raise RuntimeError('no undo here')
        self.calls.append(('start', name))

    def endBlock(self):
        self.calls.append(('end',))


class UndoBlock(unittest.TestCase):
    def test_opens_and_closes_one_named_block(self):
        u = FakeUndo()
        with core.undo_block(u, 'AcroMCP: td_set_par') as opened:
            self.assertTrue(opened)
        self.assertEqual(u.calls, [('start', 'AcroMCP: td_set_par'), ('end',)])

    def test_closes_after_an_exception_and_lets_it_through(self):
        u = FakeUndo()
        with self.assertRaises(ZeroDivisionError):
            with core.undo_block(u, 'x'):
                1 / 0
        self.assertEqual(u.calls[-1], ('end',))

    def test_disabled_opens_nothing(self):
        u = FakeUndo()
        with core.undo_block(u, 'x', enable=False) as opened:
            self.assertFalse(opened)
        self.assertEqual(u.calls, [])

    def test_a_block_that_cant_open_still_runs_the_body(self):
        u = FakeUndo(fail_start=True)
        ran = []
        with core.undo_block(u, 'x') as opened:
            ran.append(opened)
        self.assertEqual(ran, [False])
        self.assertEqual(u.calls, [])


INFO = '''Vertex Shader Compile Results:

Compiled Successfully

=============
Pixel Shader Compile Results:
ERROR: /mcp_test/bad_glsl_pixel:2: 'undefinedThing' : undeclared identifier
ERROR: 1 compilation errors.  No code generated.
'''


class GlslCompileErrors(unittest.TestCase):
    def test_keeps_the_error_lines_without_the_summary(self):
        self.assertEqual(core.glsl_compile_errors(INFO),
                         ["ERROR: /mcp_test/bad_glsl_pixel:2: 'undefinedThing' : undeclared identifier"])

    def test_a_clean_compile_has_none(self):
        self.assertEqual(core.glsl_compile_errors('Compiled Successfully\n'), [])
        self.assertEqual(core.glsl_compile_errors(None), [])


class FakeMode:
    def __init__(self, name):
        self.name = name


class FakePar:
    def __init__(self, value, mode='CONSTANT', expr='', bindExpr='', exportOP=None):
        self._value = value
        self.mode = FakeMode(mode)
        self.expr, self.bindExpr, self.exportOP = expr, bindExpr, exportOP

    def eval(self):
        return self._value


class Thing:
    def __init__(self, path):
        self.path = path


class Values(unittest.TestCase):
    def test_floats_round_to_six_significant_digits(self):
        self.assertEqual(core.compact_value(0.30000001192092896), 0.3)
        self.assertEqual(core.compact_value(1920.0), 1920)
        self.assertEqual(core.compact_value(123456789.5), 123457000)

    def test_odd_floats_become_text(self):
        self.assertEqual(core.compact_value(float('nan')), 'nan')
        self.assertEqual(core.compact_value(float('inf')), 'inf')

    def test_operators_become_their_paths(self):
        self.assertEqual(core.compact_value(Thing('/a/b')), '/a/b')

    def test_long_strings_are_cut(self):
        v = core.compact_value('x' * 500, max_len=10)
        self.assertEqual(v, 'xxxxxxxxxx...')

    def test_plain_values_pass_through(self):
        for v in (True, None, 3, 'menuItem'):
            self.assertEqual(core.compact_value(v), v)

    def test_par_summary_shows_what_drives_a_parameter(self):
        self.assertEqual(core.par_summary(FakePar(2.0)), 2)
        self.assertEqual(core.par_summary(FakePar(1.5, 'EXPRESSION', expr='absTime.seconds')),
                         {'expr': 'absTime.seconds', 'value': 1.5})
        self.assertEqual(core.par_summary(FakePar(3, 'BIND', bindExpr='op("x").par.y')),
                         {'bind': 'op("x").par.y', 'value': 3})
        self.assertEqual(core.par_summary(FakePar(0, 'EXPORT', exportOP=Thing('/c/null1'))),
                         {'export': '/c/null1', 'value': 0})


class Closest(unittest.TestCase):
    def test_suggests_similar_names(self):
        self.assertEqual(core.closest('noise2', ['noise1', 'null1', 'constant1']), ['noise1'])

    def test_suggests_names_that_start_with_it(self):
        found = core.closest('resolution', ['format', 'resolutionw', 'resolutionh'])
        self.assertEqual(sorted(found), ['resolutionh', 'resolutionw'])

    def test_is_case_insensitive_and_returns_the_real_spelling(self):
        self.assertEqual(core.closest('followtime', ['Followtime', 'Follow']), ['Followtime', 'Follow'])

    def test_nothing_alike_gives_nothing(self):
        self.assertEqual(core.closest('zzz', ['noise1', 'null1']), [])


if __name__ == '__main__':
    unittest.main()
