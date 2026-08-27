import argparse
import unittest

import numpy as np

from detect_motion import FrameMetric, build_intervals, corrected_difference, parse_roi


class MotionDetectionTests(unittest.TestCase):
    def test_parse_roi_accepts_normalized_rectangle(self):
        self.assertEqual(parse_roi("0.1,0.2,0.3,0.4"), (0.1, 0.2, 0.3, 0.4))

    def test_parse_roi_rejects_rectangle_outside_frame(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            parse_roi("0.8,0.2,0.3,0.4")

    def test_global_brightness_shift_is_removed(self):
        previous = np.full((8, 8), 50, dtype=np.uint8)
        current = np.full((8, 8), 75, dtype=np.uint8)
        valid_mask = np.full((8, 8), 255, dtype=np.uint8)
        difference, shift, raw_changed = corrected_difference(
            previous, current, valid_mask
        )
        self.assertEqual(shift, 25.0)
        self.assertEqual(float(difference.max()), 0.0)
        self.assertEqual(raw_changed, 0.0)

    def test_intervals_require_repeated_hits_and_add_roll(self):
        metrics = [
            FrameMetric(1.0, True, 0.1, 0.1, 0.0, False, []),
            FrameMetric(10.0, True, 0.1, 0.1, 0.0, False, []),
            FrameMetric(11.0, True, 0.1, 0.1, 0.0, False, []),
        ]
        intervals = build_intervals(
            metrics, minimum_hits=2, idle_hold=3.0,
            pre_roll=2.0, post_roll=3.0, duration=30.0,
        )
        self.assertEqual(len(intervals), 1)
        self.assertEqual(intervals[0]["start"], 8.0)
        self.assertEqual(intervals[0]["end"], 14.0)
        self.assertEqual(intervals[0]["hits"], 2)


if __name__ == "__main__":
    unittest.main()
