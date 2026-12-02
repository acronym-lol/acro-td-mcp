"""Follow: which operators to show, and where the network editor goes."""

import unittest

import support  # noqa: F401  (puts scripts/ on the path)
import acromcp_core as core


def box(x, y, w=130, h=90):
    return {'x': x, 'y': y, 'width': w, 'height': h}


class FollowSkipped(unittest.TestCase):
    def test_td_networks_and_acromcp_are_skipped(self):
        for path in ('/local', '/sys/quiet', '/ui/dialogs/x', '/perform', '/AcroMCP', '/AcroMCP/webserver'):
            self.assertTrue(core.follow_skipped(path, '/AcroMCP'), path)

    def test_lookalike_names_are_not(self):
        for path in ('/localthing', '/system1', '/AcroMCP2', '/project1/ui', '/trials/T11/out'):
            self.assertFalse(core.follow_skipped(path, '/AcroMCP'), path)


class Obj:
    def __init__(self, id_):
        self.id = id_


class MayCreate(unittest.TestCase):
    def test_code_that_creates_or_copies_does(self):
        for code in ("op('/p').create(noiseTOP, 'n')", "me.copy(op('a'))", "x = 1\ndef f():\n    return me.loadTox('a.tox')\nf()",
                     "[me.create(nullTOP) for _ in range(3)]", "ui.copyOPs([a])\nui.pasteOPs(me)"):
            self.assertTrue(core.may_create(code), code)

    def test_reads_dont(self):
        for code in ("op('/p/n').par.period.eval()", "[c.name for c in op('/p').children]",
                     "x = op('/p/n')\nx.par.tx = 1", "print(me.path)", "x = = 1"):
            self.assertFalse(core.may_create(code), code)


class MadeSince(unittest.TestCase):
    def test_finds_everything_above_the_base_across_any_gap(self):
        # 103 to 58,159 made and destroyed outside any write: a gap no id walk gets past
        objs = [Obj(5), Obj(100), Obj(58161), Obj(101), Obj(58160)]
        base = core.highest_id([Obj(5), Obj(100)])
        self.assertEqual([o.id for o in core.made_since(objs, base)], [101, 58160, 58161])

    def test_nothing_new(self):
        self.assertEqual(core.made_since([Obj(1), Obj(2)], 2), [])

    def test_highest_id_of_nothing_is_zero(self):
        self.assertEqual(core.highest_id([]), 0)


class FollowGroup(unittest.TestCase):
    def test_network_with_most_items_wins(self):
        items = [('/a', box(0, 0)), ('/b', box(0, 0)), ('/b', box(400, 200))]
        self.assertEqual(core.follow_group(items), ('/b', (0, 0, 530, 290)))

    def test_tie_goes_to_the_last_used(self):
        items = [('/a', box(0, 0)), ('/b', box(50, 0))]
        self.assertEqual(core.follow_group(items)[0], '/b')

    def test_empty(self):
        self.assertIsNone(core.follow_group([]))


class FollowView(unittest.TestCase):
    PANE = (2000, 1000)

    def test_in_view_does_not_move(self):
        self.assertIsNone(core.follow_view((0, 0, 130, 90), (65, 45), 1.0, self.PANE))

    def test_out_of_view_centres_without_zooming_in(self):
        x, y, z = core.follow_view((3000, 3000, 3130, 3090), (0, 0), 0.5, self.PANE)
        self.assertEqual((x, y, z), (3065, 3045, 0.5))

    def test_entering_another_network_always_moves(self):
        self.assertIsNotNone(core.follow_view((0, 0, 130, 90), (65, 45), 1.0, self.PANE, entering=True))

    def test_any_move_caps_a_close_up_zoom(self):
        # Entering a fresh COMP (opens at ~10x), or panning within one at that zoom
        _, _, z = core.follow_view((0, 0, 130, 90), (0, 0), 9.4, self.PANE, entering=True)
        self.assertEqual(z, 1.0)
        _, _, z = core.follow_view((3000, 0, 3130, 90), (0, 0), 11.0, self.PANE)
        self.assertEqual(z, 1.0)

    def test_close_up_on_work_in_view_is_left_alone(self):
        self.assertIsNone(core.follow_view((0, 0, 50, 40), (25, 20), 11.0, self.PANE))

    def test_zooms_out_to_fit_a_wide_box(self):
        x, y, z = core.follow_view((0, 0, 8000, 100), (0, 0), 1.0, self.PANE, entering=True)
        self.assertAlmostEqual(z, 2000 * 0.8 / 8000)
        self.assertEqual((x, y), (4000, 50))

    def test_parameter_panel_shifts_the_centre_right(self):
        x, _, z = core.follow_view((0, 0, 100, 100), (0, 0), 0.5, self.PANE, panel_px=400, entering=True)
        self.assertEqual(z, 0.5)
        self.assertEqual(x, 50 + 200 / 0.5)

    def test_box_hidden_under_the_parameter_panel_counts_as_out_of_view(self):
        # Pane centre at x=0, zoom 1: the panel covers network x 600..1000 on the right
        self.assertIsNotNone(core.follow_view((700, 0, 800, 90), (0, 0), 1.0, self.PANE, panel_px=400))
        self.assertIsNone(core.follow_view((-300, 0, -200, 90), (0, 0), 1.0, self.PANE, panel_px=400))


class FollowGlide(unittest.TestCase):
    def test_frames_from_seconds(self):
        self.assertEqual(core.follow_frames(0.5, 60), 30)
        self.assertEqual(core.follow_frames(0, 60), 0)
        self.assertEqual(core.follow_frames(-1, 60), 0)
        self.assertEqual(core.follow_frames(None, 60), 0)

    def test_timed_by_the_clock(self):
        # However few frames TD draws, the glide is as far along as the time says, and ends on time
        self.assertEqual(core.glide_fraction(0.25, 0.5), 0.5)
        self.assertEqual(core.glide_fraction(0.6, 0.5), 1.0)
        self.assertEqual(core.glide_fraction(-0.1, 0.5), 0.0)
        self.assertEqual(core.glide_fraction(0.1, 0), 1.0)
        self.assertEqual(core.glide_fraction(0.1, None), 1.0)

    def test_starts_and_ends_exactly(self):
        a, b = (0.0, 0.0, 1.0), (500.0, -300.0, 0.25)
        for got, want in ((core.follow_step(a, b, 0), a), (core.follow_step(a, b, 1), b)):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w)

    def test_eases_out(self):
        a, b = (0.0, 0.0, 1.0), (1000.0, 0.0, 1.0)
        xs = [core.follow_step(a, b, i / 10)[0] for i in range(11)]
        steps = [q - p for p, q in zip(xs, xs[1:])]
        self.assertTrue(all(s > 0 for s in steps))
        self.assertTrue(all(p > q for p, q in zip(steps, steps[1:])), 'each step shorter than the last')

    def test_zooming_out_moves_the_centre_with_the_visible_width(self):
        # From 11x, a plain blend would sweep the scene past while it's still magnified.
        # The centre should move in proportion to how much wider the view has grown.
        a, b = (0.0, 0.0, 11.0), (1000.0, 0.0, 1.0)
        for i in range(1, 10):
            x, _, z = core.follow_step(a, b, i / 10)
            self.assertAlmostEqual(x / 1000.0, (1 / z - 1 / 11.0) / (1 - 1 / 11.0))
        x_mid, _, z_mid = core.follow_step(a, b, 0.5)
        self.assertLess(x_mid / 1000.0, core.ease_out_cubic(0.5), 'lags while magnified')
        self.assertTrue(1.0 < z_mid < 11.0)

    def test_zoom_never_overshoots(self):
        a, b = (0.0, 0.0, 4.0), (0.0, 0.0, 0.5)
        zs = [core.follow_step(a, b, i / 20)[2] for i in range(21)]
        self.assertTrue(all(p >= q for p, q in zip(zs, zs[1:])))

    def test_view_moved(self):
        self.assertFalse(core.view_moved((10.0, 20.0, 1.0), (10.2, 19.9, 1.0004)))
        self.assertTrue(core.view_moved((10.0, 20.0, 1.0), (40.0, 20.0, 1.0)), 'panned')
        self.assertTrue(core.view_moved((10.0, 20.0, 1.0), (10.0, 20.0, 1.1)), 'zoomed')


if __name__ == '__main__':
    unittest.main()
