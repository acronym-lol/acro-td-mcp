"""The tidy layout (td_build, td_arrange) and the tidiness report after writes."""

import random
import unittest

import support  # noqa: F401
import acromcp_core as core


def node(i, x=0, y=0, w=130, h=90, docked=()):
    return {'id': i, 'x': x, 'y': y, 'w': w, 'h': h,
            'docked': [{'id': d, 'w': 130, 'h': 90} for d in docked]}


def blocks(nodes, pos):
    """Each node's box with its docked row, from the layout's positions."""
    out = {}
    for n in nodes:
        x, y = pos[n['id']]
        boxes = [(x, y, n['w'], n['h'])] + [(pos[d['id']][0], pos[d['id']][1], d['w'], d['h']) for d in n['docked']]
        lo_x = min(b[0] for b in boxes)
        lo_y = min(b[1] for b in boxes)
        hi_x = max(b[0] + b[2] for b in boxes)
        hi_y = max(b[1] + b[3] for b in boxes)
        out[n['id']] = {'x': lo_x, 'y': lo_y, 'width': hi_x - lo_x, 'height': hi_y - lo_y}
    return out


def assert_no_overlaps(test, nodes, pos):
    b = blocks(nodes, pos)
    ids = sorted(b)
    for i, a in enumerate(ids):
        for c in ids[i + 1:]:
            test.assertFalse(core.check_overlap(b[a], b[c]), f'{a} overlaps {c}: {b[a]} {b[c]}')


class Layout(unittest.TestCase):
    def test_a_chain_runs_left_to_right_on_one_level(self):
        nodes = [node('a'), node('b'), node('c')]
        pos = core.layout(nodes, [('a', 'b'), ('b', 'c')])
        self.assertEqual(pos['a'][1], pos['b'][1])
        self.assertEqual(pos['b'][1], pos['c'][1])
        self.assertLess(pos['a'][0], pos['b'][0])
        self.assertLess(pos['b'][0], pos['c'][0])
        self.assertEqual(pos['b'][0] - pos['a'][0], 130 + core.LAYOUT_GAP_X)

    def test_the_top_left_corner_is_the_origin(self):
        pos = core.layout([node('a'), node('b')], [('a', 'b')], origin=(500, 200))
        self.assertEqual(pos['a'], (500, 200 - 90))

    def test_a_branch_stacks_without_overlap(self):
        nodes = [node('a'), node('b'), node('c')]
        pos = core.layout(nodes, [('a', 'b'), ('a', 'c')])
        self.assertEqual(pos['b'][0], pos['c'][0])
        assert_no_overlaps(self, nodes, pos)

    def test_a_merge_sits_between_its_inputs(self):
        nodes = [node('a'), node('b'), node('c')]
        pos = core.layout(nodes, [('a', 'c'), ('b', 'c')])
        top_c = pos['c'][1] + 90
        tops = sorted((pos['a'][1] + 90, pos['b'][1] + 90))
        self.assertTrue(tops[0] <= top_c <= tops[1])

    def test_docked_operators_sit_in_a_row_under_their_host(self):
        nodes = [node('g', docked=['g_pixel', 'g_info']), node('out')]
        pos = core.layout(nodes, [('g', 'out')])
        gx, gy = pos['g']
        self.assertEqual(pos['g_pixel'], (gx, gy - core.DOCK_GAP - 90))
        self.assertEqual(pos['g_info'], (gx + 130 + core.DOCK_SPACE, gy - core.DOCK_GAP - 90))
        assert_no_overlaps(self, nodes, pos)

    def test_the_dock_row_matches_touchdesigner(self):
        # A GLSL TOP at (0, 0): pixel (0, -120), info (160, -120), compute (320, -120)
        offs = core.dock_offsets([('pixel', 130, 90), ('info', 130, 90), ('compute', 130, 90)])
        self.assertEqual(offs, {'pixel': (0, -120), 'info': (160, -120), 'compute': (320, -120)})

    def test_unwired_operators_go_in_rows_underneath(self):
        nodes = [node('a'), node('b'), node('note1', x=-500, y=500), node('note2')]
        pos = core.layout(nodes, [('a', 'b')])
        lowest_wired = min(pos['a'][1], pos['b'][1])
        self.assertLess(pos['note1'][1] + 90, lowest_wired)
        self.assertEqual(pos['note1'][1], pos['note2'][1])
        self.assertLess(pos['note1'][0], pos['note2'][0], 'keeps reading order: note1 was top-left')

    def test_a_loop_doesnt_hang_and_still_lays_out(self):
        nodes = [node('a'), node('b'), node('c')]
        pos = core.layout(nodes, [('a', 'b'), ('b', 'c'), ('c', 'a')])
        self.assertEqual(len(pos), 3)
        assert_no_overlaps(self, nodes, pos)

    def test_edges_to_unknown_nodes_are_ignored(self):
        pos = core.layout([node('a')], [('a', 'outside'), ('a', 'a')])
        self.assertEqual(pos, {'a': (0, -90)})

    def test_random_networks_never_overlap_and_wires_flow_forward(self):
        rng = random.Random(1234)
        for trial in range(40):
            count = rng.randint(2, 30)
            nodes = []
            for i in range(count):
                docked = [f'n{i}_d{k}' for k in range(rng.choice([1, 2, 3]))] if rng.random() < 0.2 else []
                nodes.append(node(f'n{i}', rng.randint(-2000, 2000), rng.randint(-2000, 2000),
                                  rng.choice([130, 160, 200]), rng.choice([90, 130]), docked))
            # A DAG: wires only go from lower to higher index
            edges = [(f'n{a}', f'n{b}') for a in range(count) for b in range(a + 1, count) if rng.random() < 0.12]
            pos = core.layout(nodes, edges)
            self.assertEqual(len(pos), count + sum(len(n['docked']) for n in nodes))
            assert_no_overlaps(self, nodes, pos)
            for a, b in edges:
                self.assertLess(pos[a][0], pos[b][0], f'trial {trial}: {a} -> {b} runs backwards')


class WireOrder(unittest.TestCase):
    def test_sources_first_then_what_they_feed(self):
        rank = core.wire_order(['out', 'mid', 'src', 'lone'], [('src', 'mid'), ('mid', 'out')])
        self.assertEqual(sorted(rank, key=rank.get), ['src', 'lone', 'mid', 'out'])

    def test_a_loop_still_gets_an_order(self):
        rank = core.wire_order(['a', 'b'], [('a', 'b'), ('b', 'a')])
        self.assertEqual(sorted(rank.values()), [0, 1])


class TidyReport(unittest.TestCase):
    def item(self, name, x, y, w=130, h=90, dock=None):
        return {'name': name, 'x': x, 'y': y, 'w': w, 'h': h, 'dock': dock}

    def test_a_tidy_network_reports_nothing(self):
        items = [self.item('a', 0, 0), self.item('b', 200, 0)]
        self.assertEqual(core.tidy_report(items), {})

    def test_overlaps_and_operators_left_at_the_origin(self):
        items = [self.item('a', 0, 0), self.item('b', 0, 0), self.item('c', 500, 0)]
        report = core.tidy_report(items, watch=['b'])
        self.assertEqual(report['overlaps'], [['a', 'b']])
        self.assertEqual(report['at_origin'], ['b'])

    def test_watch_limits_it_to_what_a_write_touched(self):
        items = [self.item('a', 0, 0), self.item('b', 10, 10), self.item('c', 500, 0)]
        self.assertEqual(core.tidy_report(items, watch=['c']), {})

    def test_a_docked_operator_far_from_its_host_is_stray(self):
        items = [self.item('g', 600, 300), self.item('g_pixel', 0, -120, dock='g'), self.item('h', 0, 400),
                 self.item('h_info', 0, 280, dock='h')]
        self.assertEqual(core.tidy_report(items)['stray_docks'], ['g_pixel'])
        self.assertEqual(core.tidy_report(items, watch=['g']), {'stray_docks': ['g_pixel']})

    def test_a_lone_operator_at_the_origin_is_fine(self):
        self.assertEqual(core.tidy_report([self.item('a', 0, 0)], watch=['a']), {})


if __name__ == '__main__':
    unittest.main()
