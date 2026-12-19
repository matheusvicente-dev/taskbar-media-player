import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication, QWidget

from taskbar_host import GROW_SECONDS, TaskbarHost, TaskbarSlot, _fit, _Icon, _Settler, pick_slot
from win_taskbar import RECT, TaskbarGeometry

# The real taskbar this was written on: centred, 1920 px, tray at 1634.
CENTRED = [(894, 939), (939, 983), (983, 1027)]
TRAY = 1634


def pick(busy, side, want=190, minimum=100, left=0, right=TRAY, gap=4):
    return pick_slot(busy, left, right, want, minimum, gap, side)


class PickSlotTest(unittest.TestCase):
    def test_right_side_leans_on_the_tray(self):
        self.assertEqual(pick(CENTRED, "right"), (1440, 190))

    def test_right_side_shrinks_from_the_left(self):
        self.assertEqual(pick([(400, 1500)], "right"), (1504, 126))

    def test_exact_minimum_fits_and_one_less_does_not(self):
        self.assertEqual(pick([(0, 1526)], "right"), (1530, 100))
        self.assertIsNone(pick([(0, 1527)], "right"))

    def test_right_side_without_room_by_the_tray_uses_the_next_stretch(self):
        self.assertEqual(pick([(300, 1600)], "right"), (4, 190))

    def test_left_side_takes_the_corner(self):
        self.assertEqual(pick(CENTRED, "left"), (4, 190))

    def test_left_side_goes_after_the_widgets_button(self):
        self.assertEqual(pick([(8, 160)] + CENTRED, "left"), (164, 190))
        self.assertEqual(pick([(8, 160), (300, 1000)], "left"), (164, 132))

    def test_left_aligned_taskbar_falls_back_to_the_tray(self):
        self.assertEqual(pick([(0, 45), (45, 89), (89, 133)], "left"), (1440, 190))

    def test_no_room_anywhere(self):
        for side in ("left", "right"):
            self.assertIsNone(pick([(50, 1580)], side))

    def test_empty_bar(self):
        self.assertEqual(pick([], "left"), (4, 190))
        self.assertEqual(pick([], "right"), (1440, 190))
        self.assertIsNone(pick([], "right", right=0))

    def test_touching_intervals_leave_no_stretch_between_them(self):
        self.assertIsNone(pick([(0, 800), (800, TRAY)], "right", minimum=1))

    def test_unsorted_and_overlapping_intervals(self):
        # (500, 900) hides inside (400, 1500): the edge must not go back to 900.
        self.assertEqual(pick([(1200, 1400), (500, 900), (400, 1500)], "right"), (1504, 126))

    def test_intervals_past_the_limits_are_harmless(self):
        self.assertEqual(pick([(-50, 20), (1600, 1920)], "left"), (24, 190))
        self.assertEqual(pick([(1634, 1666), (1908, 1920)], "right"), (1440, 190))

    def test_never_overlaps_and_always_keeps_the_gap(self):
        for shift in range(0, 1700, 7):
            busy = [(shift, shift + 400), (shift + 300, shift + 620)]
            for side in ("left", "right"):
                slot = pick(busy, side)
                if slot is None:
                    continue
                x, width = slot
                self.assertTrue(100 <= width <= 190)
                self.assertTrue(x >= 4 and x + width <= TRAY - 4)
                for start, end in busy:
                    self.assertTrue(x + width + 4 <= start or x - 4 >= end, (slot, busy))


def geometry(scale, origin=0):
    bar = RECT(origin, 1000, origin + int(1920 * scale), 1000 + int(48 * scale))
    notify = RECT(origin + int(TRAY * scale), bar.top, bar.right, bar.bottom)
    return TaskbarGeometry(True, bar, notify, bar, scale, False)


class FitTest(unittest.TestCase):
    def test_logical_sizes_become_physical_at_every_scale(self):
        for scale, expected in (
            (1.0, TaskbarSlot(1440, 0, 190, 48, 1.0)),
            (1.25, TaskbarSlot(1799, 0, 238, 60, 1.25)),
            (1.5, TaskbarSlot(2160, 0, 285, 72, 1.5)),
        ):
            icons = [_Icon(int(894 * scale), int(1027 * scale), False)]
            self.assertEqual(_fit(icons, geometry(scale), "right", 190, 100)[0], expected)

    def test_is_relative_to_a_taskbar_away_from_the_screen_origin(self):
        icons = [_Icon(894, 1027, False)]
        self.assertEqual(_fit(icons, geometry(1.0, origin=-1920), "right", 190, 100)[0].x, 1440)

    def test_leans_on_a_tray_icon_that_grew_before_the_tray_window(self):
        icons = [_Icon(894, 1027, False), _Icon(1602, 1634, True)]
        self.assertEqual(_fit(icons, geometry(1.0), "right", 190, 100)[0].x, 1408)


class SettlerTest(unittest.TestCase):
    def setUp(self):
        self.settler = _Settler()
        self.wide = TaskbarSlot(1440, 0, 190, 48, 1.0)
        self.narrow = TaskbarSlot(1504, 0, 126, 48, 1.0)
        self.assertTrue(self.settler.update(self.wide, [(0, 1027)], "key", 0.0))

    def test_shrinks_at_once_and_grows_after_the_delay(self):
        crowded, free = [(0, 1500)], [(0, 1027)]
        self.assertTrue(self.settler.update(self.narrow, crowded, "key", 1.0))
        self.assertFalse(self.settler.update(self.wide, free, "key", 1.1))
        self.assertFalse(self.settler.update(self.wide, free, "key", 1.1 + GROW_SECONDS / 2))
        self.assertTrue(self.settler.update(self.wide, free, "key", 1.1 + GROW_SECONDS))
        self.assertEqual(self.settler.current, self.wide)

    def test_flicker_never_grows(self):
        self.settler.update(self.narrow, [(0, 1500)], "key", 1.0)
        for tick in range(20):
            slot, edge = ((self.wide, 1027), (self.narrow, 1500))[tick % 2]
            self.assertFalse(self.settler.update(slot, [(0, edge)], "key", 1.1 + tick / 10))

    def test_no_room_is_reported_at_once(self):
        self.assertTrue(self.settler.update(None, [(0, 1600)], "key", 1.0))
        self.assertIsNone(self.settler.current)

    def test_new_settings_apply_at_once(self):
        self.assertTrue(self.settler.update(self.narrow, [(0, 1027)], "other", 0.1))

    def test_same_slot_is_reported_once(self):
        self.assertFalse(self.settler.update(self.wide, [(0, 1027)], "key", 9.0))

    def test_first_answer_is_reported_even_when_there_is_no_room(self):
        self.assertTrue(_Settler().update(None, [(0, 1920)], "key", 0.0))


class PlaceTest(unittest.TestCase):
    def test_leaves_the_strip_that_opens_an_auto_hidden_taskbar_uncovered(self):
        app = QApplication.instance() or QApplication([])
        window = QWidget()
        host = TaskbarHost(window, "right", 190, 100)
        host._taskbar = window  # embedded, as far as _place can tell; _hwnd stays 0, so Win32 is a no-op
        seen = []
        host.slot_changed.connect(seen.append)
        slot = TaskbarSlot(1440, 0, 190, 48, 1.0)
        host._place(slot)
        ratio = window.devicePixelRatioF()
        self.assertEqual(window.mask().boundingRect().getRect(), (0, 4, round(190 / ratio), round(48 / ratio) - 4))
        self.assertEqual(seen, [slot])
        del app


if __name__ == "__main__":
    unittest.main()
