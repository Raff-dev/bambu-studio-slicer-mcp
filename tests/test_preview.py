import math
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from bambu_slicer.preview import preview, report

GCODE = b"""; model printing time: 23m 7s; total estimated time: 1h 2m 3s
; total filament weight [g] : 12.35
; printer_model = Sample
; filament_type = PLA
; nozzle_diameter = 0.4
; wall_loops = 4
; sparse_infill_density = 25%
; sparse_infill_pattern = grid
M83
; Z_HEIGHT: 0.2
; FEATURE: Custom
G1 X-50 Y-50 E20
G1 X0 Y0
; FEATURE: Outer wall
; LINE_WIDTH: 0.4
G2 X10 Y0 I5 J0 E1
G3 X0 Y0 I-5 J0 E1
; WIPE_START
G1 X200 Y250 E10
; WIPE_END
G1 X0 Y0
; FEATURE: Sparse infill
G1 X10 E1
; Z_HEIGHT: 0.4
G90
M82
G92 E0
; FEATURE: Bridge
G1 X12 E2
G1 X20 E1
G91
; FEATURE: Overhang wall
G1 Y3 E3
; FEATURE: Overhang wall
G1 Y-3 E4
; FEATURE: Custom
G1 Y200 E5
"""


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sample.gcode"
        self.path.write_bytes(GCODE)

    def test_multiple_spools(self):
        self.path.write_bytes(GCODE.replace(b"12.35", b"19.11,7.30"))
        result = report(self.path)
        self.assertEqual(result["grams"], 26.41)
        self.assertEqual(result["grams_by_slot"], [19.11, 7.30])

    def test_summary_from_archive(self):
        archive = self.path.with_suffix(".3mf")
        with ZipFile(archive, "w") as z:
            z.writestr("Metadata/plate_1.gcode", GCODE)
        result = report(archive)
        self.assertEqual(result, report(self.path))
        self.assertEqual(result["layers"], 2)
        self.assertEqual(result["machine"], "Sample")
        self.assertEqual(result["filament"], "PLA")
        self.assertEqual(result["seconds"], 3723)
        self.assertEqual(result["grams"], 12.35)
        self.assertEqual(result["nozzle_mm"], 0.4)
        self.assertEqual(result["walls"], 4)
        self.assertEqual(result["infill_percent"], 25)
        self.assertEqual(result["pattern"], "grid")
        self.assertEqual(result["bridge_layers"], 1)
        self.assertEqual(result["overhang_layers"], 1)
        self.assertEqual(result["support_layers"], 0)
        self.assertEqual(len(result["warnings"]), 2)

    def test_preview_arcs_exclude_purge_and_wipe(self):
        result, png = preview(self.path)
        self.assertEqual(result["layer"], 1)
        self.assertEqual(result["z_mm"], 0.2)
        self.assertEqual(result["layer_features"], ["Infill", "Walls"])
        self.assertAlmostEqual(result["path_mm"]["Walls"], 10 * math.pi, delta=0.02)
        self.assertEqual(result["path_mm"]["Infill"], 10)
        self.assertEqual(result["bounds_mm"], [-0.2, -0.2, 10.2, 5.2])
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (1200, 720))
            image.verify()

    def test_absolute_extrusion_and_relative_moves(self):
        result, _ = preview(self.path, 2)
        self.assertEqual(result["z_mm"], 0.4)
        self.assertEqual(result["path_mm"], {"Overhang": 6, "Bridge": 2})

    def test_support_counts_distinct_layers(self):
        self.path.write_bytes(GCODE.replace(b"Overhang wall", b"Support interface"))
        result = report(self.path)
        self.assertEqual(result["support_layers"], 1)
        self.assertEqual(result["overhang_layers"], 0)

    def test_unavailable_layer(self):
        for layer in (0, -1, 3, 1.5, True):
            with self.assertRaisesRegex(ValueError, "1 to 2"):
                preview(self.path, layer)
        self.path.write_bytes(b"; Z_HEIGHT: 0.2\n; FEATURE: Inner wall\nG1 X1 Y2\n")
        with self.assertRaisesRegex(ValueError, "No supported"):
            preview(self.path)

    def test_invalid_archive_or_unannotated_file(self):
        archive = self.path.with_suffix(".3mf")
        archive.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            preview(archive)
        with ZipFile(archive, "w") as z:
            z.writestr("Metadata/plate_1.gcode", GCODE)
            z.writestr("Metadata/plate_2.gcode", GCODE)
        with self.assertRaisesRegex(ValueError, "single sliced plate"):
            report(archive)
        self.path.write_bytes(b"G1 X1 E1\n")
        with self.assertRaisesRegex(ValueError, "annotations"):
            preview(self.path)

    def test_bounded_decompression(self):
        archive = self.path.with_suffix(".3mf")
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("Metadata/plate_1.gcode", GCODE * 100)
        with (
            patch("bambu_slicer.preview.LIMIT", 2048),
            self.assertRaisesRegex(ValueError, "Expanded"),
        ):
            report(archive)
