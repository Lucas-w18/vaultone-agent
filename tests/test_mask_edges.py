"""Also run with python -m unittest tests.test_mask_edges in the OpenCV environment."""
import importlib.util
import runpy
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(importlib.util.find_spec("cv2"), "optional OpenCV environment")
class MaskEdgesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "harness/builtin_skills/ad-review/scripts/mask_edges.py"
        cls.tool = runpy.run_path(str(path))

    def test_distinguish_interior_holes_from_displaced_boundary(self):
        import numpy as np

        ref = np.zeros((16, 20), dtype=bool)
        ref[2:14, 2:14] = True
        shifted = np.roll(ref, 3, axis=1)
        score = self.tool["compare"](ref, shifted)
        self.assertEqual(score["edge_max_px"], 3)
        self.assertEqual(score["edge_p95_px"], 3)
        self.assertEqual(score["missing_pixels"], 36)
        self.assertEqual(score["extra_pixels"], 36)
        self.assertAlmostEqual(score["iou"], 0.6)
        hole = ref.copy()
        hole[7:9, 7:9] = False
        score = self.tool["compare"](ref, hole)
        self.assertEqual(score["edge_mean_px"], 0)
        self.assertEqual(score["new_hole_pixels"], 4)
        self.assertEqual(self.tool["compare"](hole, ref)["filled_hole_pixels"], 4)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            self.tool["compare"](ref, ref.T)

    def test_threshold_and_invalid_masks(self):
        import cv2
        import numpy as np

        with tempfile.TemporaryDirectory() as folder:
            def read(image):
                path = Path(folder) / "mask.png"
                path.write_bytes(cv2.imencode(".png", image)[1])
                return self.tool["read_mask"](path)

            gray = np.array([[0, 127], [128, 255]], dtype=np.uint8)
            np.testing.assert_array_equal(read(np.repeat(gray[:, :, None], 3, axis=2)), gray >= 128)
            for bad in (gray.astype(np.uint16), gray * 0, np.dstack([gray, gray, gray * 0])):
                with self.assertRaises(ValueError):
                    read(bad)
