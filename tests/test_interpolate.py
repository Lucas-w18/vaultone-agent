"""Run with python -m unittest tests.test_interpolate in the OpenCV environment."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from harness.gpu import model_turn


@unittest.skipUnless(importlib.util.find_spec("cv2"), "optional OpenCV environment")
class InterpolationTests(unittest.TestCase):
    def test_single_shot(self):
        import cv2
        import numpy as np

        from scripts.interpolate import convert

        with tempfile.TemporaryDirectory() as folder, model_turn():
            source = Path(folder) / "source.avi"
            writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"FFV1"), 12, (96, 64))
            texture = np.random.default_rng(42).integers(0, 256, (64, 96, 3), dtype=np.uint8)
            end = np.roll(texture, 4, axis=1)
            writer.write(texture)
            writer.write(end)
            writer.release()

            for interpolate in (False, True):
                target = Path(folder) / f"{interpolate}.avi"
                convert(source, target, interpolate)
                reader = cv2.VideoCapture(str(target))
                try:
                    self.assertEqual(reader.get(cv2.CAP_PROP_FPS), 24)
                    a, middle, b, tail = [reader.read()[1] for _ in range(4)]
                    self.assertFalse(reader.read()[0])
                finally:
                    reader.release()
                np.testing.assert_array_equal(a, texture)
                np.testing.assert_array_equal(b, end)
                np.testing.assert_array_equal(tail, end)
                if interpolate:
                    expected = np.roll(texture, 2, axis=1)
                    self.assertLess(cv2.absdiff(middle, expected).mean(), cv2.absdiff(a, expected).mean())
                else:
                    np.testing.assert_array_equal(middle, a)
                with self.assertRaises(FileExistsError):
                    convert(source, target, interpolate)
                rejected = Path(folder) / "wrong-rate.avi"
                with self.assertRaisesRegex(ValueError, "12 fps"):
                    convert(target, rejected, interpolate)
                self.assertFalse(rejected.exists())
