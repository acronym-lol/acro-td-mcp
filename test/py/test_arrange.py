"""The tidy layout (td_build, td_arrange) and the tidiness report after writes."""

import json
import os
import random
import unittest

import support  # noqa: F401
import acromcp_core as core

# Networks agents built in the trials (test/trials), as td_arrange sees them: sizes, wires
# with their input index, docked operators. Only the structure; where they sat is ignored.
NETWORKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'networks.json')


def node(i, x=0, y=0, w=130, h=90, docked=()):
    return {'id': i, 'x': x, 'y': y, 'w': w, 'h': h,
            'docked': [{'id': d, 'w': 130, 'h': 90} for d in docked]}


def trial_networks():
    with open(NETWORKS, encoding='utf-8') as f:
        return json.load(f)


def wires(nodes):
    return [(src, n['id'], k) for n in nodes for k, src in n['inputs']]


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


class WiresStayOffOperators(unittest.TestCase):
    def test_a_wire_that_skips_columns_runs_in_a_lane(self):
        nodes = [node(i) for i in 'abcd']
        edges = [('a', 'b', 0), ('b', 'c', 0), ('c', 'd', 0), ('a', 'd', 1)]
        pos = core.layout(nodes, edges)
        self.assertEqual(core.wire_hits(nodes, edges, pos), [])

    def test_a_source_sits_just_left_of_what_it_feeds(self):
        nodes = [node(i) for i in ('a', 'b', 'c', 'd', 'src')]
        pos = core.layout(nodes, [('a', 'b'), ('b', 'c'), ('c', 'd'), ('src', 'd', 1)])
        self.assertEqual(pos['src'][0], pos['c'][0])

    def test_docked_operators_keep_their_order(self):
        g = node('g')
        g['docked'] = [{'id': 'compute', 'w': 130, 'h': 90, 'x': 320}, {'id': 'pixel', 'w': 130, 'h': 90, 'x': 0},
                       {'id': 'info', 'w': 130, 'h': 90, 'x': 160}]
        pos = core.layout([g, node('out')], [('g', 'out')])
        self.assertLess(pos['pixel'][0], pos['info'][0])
        self.assertLess(pos['info'][0], pos['compute'][0])

    def test_a_docked_row_can_end_at_its_hosts_right_edge(self):
        offs = core.dock_offsets([('pixel', 130, 90), ('info', 130, 90)], host_w=130, side='left')
        self.assertEqual(offs, {'pixel': (-160, -120), 'info': (0, -120)})

    def test_trial_networks_have_no_wires_over_operators(self):
        over_docks = 0
        for name, nodes in trial_networks().items():
            edges = wires(nodes)
            pos = core.layout(nodes, edges)
            docks = {d['id'] for n in nodes for d in n['docked']}
            hits = core.wire_hits(nodes, edges, pos)
            self.assertEqual([h for h in hits if h[2] not in docks], [], f'{name}: wires over operators')
            over_docks += sum(1 for h in hits if h[2] in docks)
            assert_no_overlaps(self, nodes, pos)
        # A few are unavoidable: a wire changing rows right beside a docked GLSL crosses its
        # row on one side or the other. The old layout crossed docked operators 47 times.
        self.assertLessEqual(over_docks, 4)

    def test_wire_crosses_ignores_a_graze(self):
        pts = core.wire_points((0, 0, 100, 100), (300, 0, 400, 100))
        self.assertFalse(core.wire_crosses(pts, (150, 52, 250, 150)), 'only touches the bottom edge')
        self.assertTrue(core.wire_crosses(pts, (150, 0, 250, 100)))


class Frames(unittest.TestCase):
    def frame(self, fid, members, title='Group', body=''):
        return {'id': fid, 'members': members, 'title': title, 'body': body, 'title_h': core.FRAME_TITLE,
                'x': 0, 'y': 0, 'w': 300, 'h': 200}

    def boxes(self, nodes, pos):
        out = {}
        for n in nodes:
            x, y = pos[n['id']]
            out[n['id']] = (x, y, x + n['w'], y + n['h'])
            for d in n['docked']:
                dx, dy = pos[d['id']]
                out[d['id']] = (dx, dy, dx + d['w'], dy + d['h'])
        return out

    def assertInside(self, box, frame, header):
        fx, fy, fw, fh = frame
        self.assertTrue(fx < box[0] and box[2] < fx + fw and fy < box[1] and box[3] <= fy + fh - header,
                        f'{box} is not inside {frame} under a {header} header')

    def test_members_sit_inside_their_frame_under_its_text(self):
        body = 'Advects dye through the velocity field, then fades it a little each frame.'
        nodes = [node('a'), node('b'), node('c', docked=['c_info']), node('out')]
        frames = [self.frame('f', ['a', 'b', 'c'], body=body)]
        pos, framed = core.layout_framed(nodes, [('a', 'b'), ('b', 'c'), ('c', 'out')], frames)
        box = self.boxes(nodes, pos)
        header = core.frame_header('Group', body, framed['f'][2])
        for i in ('a', 'b', 'c', 'c_info'):
            self.assertInside(box[i], framed['f'], header)
        fx, fy, fw, fh = framed['f']
        self.assertGreaterEqual(box['out'][0], fx + fw, 'out is outside, to the right')
        self.assertEqual(pos['f'], (fx, fy))

    def test_a_wire_from_outside_keeps_a_lane_through_the_frame(self):
        nodes = [node(i) for i in ('src', 'a', 'b', 'c')]
        edges = [('a', 'b', 0), ('b', 'c', 0), ('src', 'c', 1)]
        pos, _ = core.layout_framed(nodes, edges, [self.frame('f', ['a', 'b', 'c'])])
        self.assertEqual(core.wire_hits(nodes, edges, pos), [])

    def test_frames_can_hold_frames(self):
        nodes = [node(i) for i in ('a', 'b', 'c')]
        frames = [self.frame('outer', ['inner', 'c']), self.frame('inner', ['a', 'b'])]
        pos, framed = core.layout_framed(nodes, [('a', 'b'), ('b', 'c')], frames)
        ix, iy, iw, ih = framed['inner']
        self.assertInside((ix, iy, ix + iw, iy + ih), framed['outer'], core.FRAME_TITLE)
        box = self.boxes(nodes, pos)
        self.assertInside(box['a'], framed['inner'], core.FRAME_TITLE)
        self.assertInside(box['c'], framed['outer'], core.FRAME_TITLE)

    def test_an_empty_frame_keeps_its_size(self):
        frames = [self.frame('note', [])]
        pos, framed = core.layout_framed([node('a'), node('b')], [('a', 'b')], frames)
        self.assertEqual(framed['note'][2:], (300, 200))

    def test_random_frames_hold_their_members_and_never_overlap(self):
        rng = random.Random(99)
        for trial in range(30):
            count = rng.randint(4, 24)
            nodes = [node(f'n{i}', docked=[f'n{i}_d'] if rng.random() < 0.2 else []) for i in range(count)]
            edges = [(f'n{a}', f'n{b}', 0) for a in range(count) for b in range(a + 1, count) if rng.random() < 0.15]
            ids = [n['id'] for n in nodes]
            rng.shuffle(ids)
            frames, start = [], 0
            for f in range(rng.randint(1, 3)):
                take = rng.randint(1, max(1, count // 3))
                if start + take <= count:
                    frames.append(self.frame(f'f{f}', ids[start:start + take], body='x' * rng.randint(0, 120)))
                    start += take
            pos, framed = core.layout_framed(nodes, edges, frames)
            box = self.boxes(nodes, pos)
            owner = {m: f['id'] for f in frames for m in f['members']}
            for n in nodes:
                own = owner.get(n['id'])
                parts = [n['id']] + [d['id'] for d in n['docked']]
                for fid, fb in framed.items():
                    header = core.frame_header('Group', frames[int(fid[1:])]['body'], fb[2])
                    for p in parts:
                        if fid == own:
                            self.assertInside(box[p], fb, header)
                        else:
                            self.assertFalse(core.check_overlap(
                                {'x': box[p][0], 'y': box[p][1], 'width': box[p][2] - box[p][0], 'height': box[p][3] - box[p][1]},
                                {'x': fb[0], 'y': fb[1], 'width': fb[2], 'height': fb[3]}),
                                f'trial {trial}: {p} overlaps {fid}')
            keys = sorted(framed)
            for i, a in enumerate(keys):
                for b in keys[i + 1:]:
                    fa, fb = framed[a], framed[b]
                    self.assertFalse(core.check_overlap({'x': fa[0], 'y': fa[1], 'width': fa[2], 'height': fa[3]},
                                                        {'x': fb[0], 'y': fb[1], 'width': fb[2], 'height': fb[3]}),
                                     f'trial {trial}: {a} overlaps {b}')

    def test_the_header_grows_with_the_body(self):
        short = core.frame_header('T', '', 400)
        one = core.frame_header('T', 'One line.', 400)
        many = core.frame_header('T', 'word ' * 100, 400)
        self.assertEqual(short, core.FRAME_TITLE)
        self.assertLess(short, one)
        self.assertLess(one, many)

    def test_fit_frame_encloses_the_boxes_and_its_title(self):
        x, y, w, h = core.fit_frame([(0, 0, 130, 90), (200, -200, 330, -110)], 'A rather long title for two')
        self.assertEqual((x, y), (-core.FRAME_PAD, -200 - core.FRAME_PAD))
        self.assertGreaterEqual(w, 330 + 2 * core.FRAME_PAD)
        self.assertEqual(y + h, 90 + core.FRAME_PAD + core.FRAME_TITLE)

    def test_annotation_names_come_from_the_title(self):
        self.assertEqual(core.annotation_name('Pressure solve'), 'annot_pressure_solve')
        self.assertEqual(core.annotation_name('  Dye: advect + fade!'), 'annot_dye_advect_fade')
        self.assertEqual(core.annotation_name('***'), 'annot_note')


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
