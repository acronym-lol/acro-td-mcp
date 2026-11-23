"""td_view and td_values helpers: sizes, blank checks, stats, comparisons, cache files."""

import unittest

import support  # noqa: F401
import acromcp_core as core


class ViewSize(unittest.TestCase):
    def test_the_longest_side_matches_the_preset_and_the_aspect_holds(self):
        self.assertEqual(core.view_size(1920, 1080, 512), (512, 288))
        self.assertEqual(core.view_size(1080, 1920, 256), (144, 256))

    def test_never_grows_past_the_source(self):
        self.assertEqual(core.view_size(200, 100, 1024), (200, 100))

    def test_never_shrinks_below_one_pixel(self):
        self.assertEqual(core.view_size(10000, 1, 256), (256, 1))
        self.assertEqual(core.view_size(0, 0, 256), (1, 1))

    def test_viewers_use_a_panels_aspect_or_16_9(self):
        self.assertEqual(core.viewer_aspect(400, 300), (400.0, 300.0))
        self.assertEqual(core.viewer_aspect(), (16.0, 9.0))
        self.assertEqual(core.viewer_aspect(0, 300), (16.0, 9.0))


class BlankNote(unittest.TestCase):
    def test_variation_means_no_note(self):
        self.assertIsNone(core.blank_note([0, 0, 0], [0.5, 0.2, 0.1], [0.2, 0.1, 0.05]))

    def test_all_black(self):
        self.assertEqual(core.blank_note([0, 0, 0], [0, 0, 0], [0, 0, 0]), 'The image is all black.')

    def test_one_flat_colour(self):
        self.assertEqual(core.blank_note([1, 0, 0], [1, 0, 0], [1, 0, 0]),
                         'The image is one flat colour: rgb(255, 0, 0).')

    def test_fully_transparent_comes_first(self):
        self.assertEqual(core.blank_note([0, 0, 0], [1, 1, 1], [0.5] * 3, alpha_max=0.0),
                         'The image is fully transparent.')


class Stats(unittest.TestCase):
    def test_channel_stats(self):
        self.assertEqual(core.channel_stats('tx', [1.0, 3.0, 2.0]),
                         {'name': 'tx', 'min': 1, 'max': 3, 'mean': 2, 'last': 2})
        self.assertEqual(core.channel_stats('empty', []), {'name': 'empty'})

    def test_grid_rows_round(self):
        self.assertEqual(core.grid_rows([[[0.123456, 1, 0]]]), [[[0.123, 1.0, 0.0]]])

    def test_compare_grids(self):
        a = [[[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]]]
        b = [[[0.5, 0.0, 0.0], [1.0, 1.0, 1.0]]]
        self.assertEqual(core.compare_grids(a, b), {'mean_abs': round(0.5 / 6, 4), 'max_abs': 0.5})
        self.assertIsNone(core.compare_grids([], []))

    def test_compare_channels_matches_by_name(self):
        a = [{'name': 'x', 'mean': 1, 'last': 2}, {'name': 'only_a', 'mean': 0, 'last': 0}]
        b = [{'name': 'x', 'mean': 1.5, 'last': 1}]
        self.assertEqual(core.compare_channels(a, b), [{'name': 'x', 'mean': 0.5, 'last': -1}])


class Viewer(unittest.TestCase):
    def test_settled_once_drawn_and_unchanged(self):
        self.assertFalse(core.viewer_settled(None, 0.5))      # first look
        self.assertFalse(core.viewer_settled(0.0, 0.0))       # nothing drawn yet
        self.assertFalse(core.viewer_settled(0.002, 0.4))     # still drawing
        self.assertTrue(core.viewer_settled(0.4, 0.405))


class Files(unittest.TestCase):
    def test_file_names_are_unique_and_safe(self):
        self.assertEqual(core.view_file_name('out1', 7, 'jpg'), 'out1_0007.jpg')
        self.assertEqual(core.view_file_name('a/b:c', 1, 'png'), 'a_b_c_0001.png')

    def test_stale_files_keeps_the_newest(self):
        names = [('a', 1), ('b', 3), ('c', 2)]
        self.assertEqual(core.stale_files(names, keep=2), ['a'])
        self.assertEqual(core.stale_files(names, keep=5), [])

    def test_dead_view_folders(self):
        alive = {100}.__contains__
        self.assertEqual(core.dead_view_folders(['views-100', 'views-200', 'other', 'views-x'], alive), ['views-200'])


if __name__ == '__main__':
    unittest.main()
