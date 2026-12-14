import json
import unittest
from itertools import combinations
from math import pi

import numpy as np
import trimesh

from bambu_slicer.geometry import analyze, place


class GeometryTests(unittest.TestCase):
    def test_bore_axes_dimensions_and_center(self):
        for axis, around in (("X", [0, 1, 0]), ("Y", [1, 0, 0]), ("Z", [0, 0, 1])):
            with self.subTest(axis=axis):
                ring = trimesh.creation.annulus(2.4, 7.5, 10, sections=64)
                ring.apply_transform(
                    trimesh.transformations.rotation_matrix(pi / 2, around)
                )
                ring.apply_translation([35, -4, 6])
                result = analyze(ring)
                json.dumps(result, allow_nan=False)
                (hole,) = result["through_holes"]
                self.assertEqual(hole["axis"], axis)
                self.assertEqual(hole["diameter_mm"], 4.8)
                self.assertEqual(hole["bore_length_mm"], 10)
                self.assertEqual(hole["center_mm"], [35, -4, 6])

    def test_blocked_axis_and_solid_do_not_report_holes(self):
        ring = trimesh.creation.annulus(2.4, 7.5, 10)
        cap = trimesh.creation.cylinder(7.5, 1).apply_translation([0, 0, -5.5])
        self.assertEqual(analyze(cap)["through_holes"], [])
        self.assertEqual(analyze(ring + cap)["through_holes"], [])

    def test_sampled_wall_and_nozzle_threshold(self):
        ring = trimesh.creation.annulus(1, 1.3, 5)
        result = analyze(ring)
        self.assertAlmostEqual(result["minimum_sampled_wall_mm"], 0.3, places=2)
        self.assertTrue(any("nozzle" in warning for warning in result["warnings"]))
        self.assertEqual(analyze(ring, 0.2)["warnings"], [])
        for nozzle in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                analyze(ring, nozzle)

    def test_bed_contact_overhang_and_open_mesh(self):
        base = trimesh.creation.box([10, 20, 1])
        roof = trimesh.creation.box([12, 4, 3]).apply_translation([0, 0, 5])
        self.assertEqual(analyze(base)["overhang_area_mm2"], 0)
        result = analyze(base + roof)
        self.assertEqual(result["bed_contact_area_mm2"], 200)
        self.assertEqual(result["overhang_area_mm2"], 48)
        self.assertTrue(result["warnings"])
        base.update_faces(np.arange(11))
        result = analyze(base)
        self.assertIsNone(result["minimum_sampled_wall_mm"])
        self.assertTrue(any("open" in warning for warning in result["warnings"]))


class PlacementTests(unittest.TestCase):
    def test_mixed_copies_fit_without_overlap_and_preserve_order(self):
        a = trimesh.creation.cylinder(5, 12).apply_translation([10, 20, -8])
        b = trimesh.creation.box([12, 15, 2])
        original = a.vertices.copy()
        models = place([(a, 20), (b, 15)], (180, 180, 180), gap=3, margin=5)
        np.testing.assert_array_equal(a.vertices, original)
        self.assertEqual(len(models), 35)
        for i, model in enumerate(models):
            self.assertAlmostEqual(model.volume, a.volume if i < 20 else b.volume)
            low, high = model.bounds
            self.assertAlmostEqual(low[2], 0)
            self.assertGreaterEqual(low[:2].min(), 5 - 1e-6)
            self.assertLessEqual(high[:2].max(), 175 + 1e-6)
        for one, two in combinations(models, 2):
            distance = np.maximum(
                one.bounds[0] - two.bounds[1], two.bounds[0] - one.bounds[1]
            )
            self.assertGreaterEqual(distance[:2].max(), 3 - 1e-6)

    def test_in_plane_turn_and_exact_fit(self):
        model = trimesh.creation.box([25, 12, 5])
        (placed,) = place([(model, 1)], (16, 29, 5), gap=3, margin=2)
        np.testing.assert_allclose(placed.bounds, [[2, 2, 0], [14, 27, 5]])

    def test_auto_orient_prefers_large_face_and_respects_height(self):
        model = trimesh.creation.box([2, 10, 20])
        with self.assertRaises(ValueError):
            place([(model, 1)], (30, 30, 3), 0, 0)
        for height in (3, 30):
            (flat,) = place([(model, 1)], (30, 30, height), 0, 0, auto_orient=True)
            self.assertAlmostEqual(flat.extents[2], 2)
            self.assertEqual(analyze(flat)["bed_contact_area_mm2"], 200)

    def test_overflow_and_invalid_inputs(self):
        model = trimesh.creation.box([10, 10, 4])
        bed = (20, 10, 10)
        self.assertEqual(len(place([(model, 2)], bed, 0, 0)), 2)
        for n, gap, margin in (
            (2, 1, 0),
            (1, 0, 1),
            (0, 0, 0),
            (1, -1, 0),
            (1, 0, float("nan")),
        ):
            with self.assertRaises(ValueError):
                place([(model, n)], bed, gap, margin)
        with self.assertRaises(ValueError):
            place([], bed, 0, 0)
