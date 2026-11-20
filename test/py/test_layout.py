"""Bounds, overlap and find-empty: the baseline the layout work in Phase 3 builds on."""

import random
import unittest

import support
import acromcp_core as core
from support import FakeOp


def box(x, y, w, h):
    return {'x': x, 'y': y, 'width': w, 'height': h}


class TestBounds(unittest.TestCase):

    def test_operator_alone(self):
        b = core.get_bounds(FakeOp('a', 10, 20, 130, 90))
        self.assertEqual(b, {'x': 10, 'y': 20, 'width': 130, 'height': 90, 'docked': []})

    def test_includes_docked_operators(self):
        dock = FakeOp('a_pixel', 0, -100, 100, 60)
        b = core.get_bounds(FakeOp('a', 10, 20, 130, 90, docked=[dock]))
        self.assertEqual((b['x'], b['y'], b['width'], b['height']), (0, -100, 140, 210))
        self.assertEqual(b['docked'], [{'name': 'a_pixel', 'path': '/test/a_pixel',
                                        'x': 0, 'y': -100, 'width': 100, 'height': 60}])

    def test_all_bounds_names_each_child(self):
        out = core.get_all_bounds([FakeOp('a'), FakeOp('b', 200)])
        self.assertEqual([(b['name'], b['path'], b['x']) for b in out],
                         [('a', '/test/a', 0), ('b', '/test/b', 200)])


class TestOverlap(unittest.TestCase):

    def test_overlapping(self):
        self.assertTrue(core.check_overlap(box(0, 0, 10, 10), box(5, 5, 10, 10)))
        self.assertTrue(core.check_overlap(box(0, 0, 10, 10), box(2, 2, 2, 2)))

    def test_touching_edges_do_not_overlap(self):
        self.assertFalse(core.check_overlap(box(0, 0, 10, 10), box(10, 0, 10, 10)))
        self.assertFalse(core.check_overlap(box(0, 0, 10, 10), box(0, 10, 10, 10)))

    def test_apart(self):
        self.assertFalse(core.check_overlap(box(0, 0, 10, 10), box(50, 50, 10, 10)))


class TestFindEmpty(unittest.TestCase):

    def test_empty_network_uses_the_start(self):
        self.assertEqual(core.find_empty_area([], 300, 200), [0, 0])
        self.assertEqual(core.find_empty_area([], 300, 200, start_x=40, start_y=-20), [40, -20])

    def test_goes_beside_a_node_at_the_origin(self):
        bounds = core.get_all_bounds([FakeOp('a', 0, 0, 130, 90)])
        # Nearest candidate that keeps the 50 margin: right of the node or below it
        self.assertIn(core.find_empty_area(bounds, 130, 90), ([180, 0], [0, 140]))

    def test_result_keeps_the_margin_from_every_node(self):
        rng = random.Random(1234)
        for _ in range(200):
            ops = [FakeOp(f'n{i}', rng.randrange(-1000, 1000, 10), rng.randrange(-1000, 1000, 10),
                          rng.choice((100, 130, 200)), rng.choice((60, 90, 130)))
                   for i in range(rng.randint(1, 25))]
            bounds = core.get_all_bounds(ops)
            w, h, margin = rng.choice((130, 300)), rng.choice((90, 200)), 50
            x, y = core.find_empty_area(bounds, w, h, margin=margin)
            placed = box(x, y, w, h)
            for b in bounds:
                padded = box(b['x'] - margin, b['y'] - margin,
                             b['width'] + 2 * margin, b['height'] + 2 * margin)
                if core.check_overlap(placed, padded):
                    # Only the documented far-right fallback may break the rule,
                    # and only vertically: it is still right of every node.
                    right = max(bb['x'] + bb['width'] for bb in bounds)
                    self.assertEqual(x, right + margin, 'overlap outside the fallback')
                    break


if __name__ == '__main__':
    unittest.main()
