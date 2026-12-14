import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import trimesh
from pydantic import ValidationError

import bambu_slicer as b
from bambu_slicer import jobs, models


class Jobs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.box = trimesh.creation.box(extents=(6, 12, 24))

    def test_xyz_scale(self):
        settings = b.Settings(rotate_x=90, rotate_y=90, rotate_z=90, scale=0.5)
        mesh = jobs.transform(self.box, settings)
        np.testing.assert_allclose(mesh.extents, [12, 6, 3])
        np.testing.assert_allclose(self.box.extents, [6, 12, 24])

    def test_invalid_solid(self):
        self.box.invert()
        with self.assertRaises(ValueError):
            jobs.transform(self.box, b.Settings())

    def test_exclusion_tower_and_brim(self):
        config = {
            "machine": {
                "printable_area": ["0x0", "180x0", "180x180", "0x180"],
                "printable_height": "180",
                "bed_exclude_area": ["0x0", "18x0", "18x28", "0x28"],
            },
            "process": {"layer_height": "0.05", "brim_object_gap": "0.1"},
        }
        settings = b.PlateSettings(brim_mm=3)
        items = [(self.box, b.Part(model="a.stl", slot=slot)) for slot in (2, 1)]
        meshes, slots = jobs.layout(items, config, settings, ["#112233", "#ABCDEF"])
        self.assertEqual(slots, [2, 1])
        for mesh in meshes:
            self.assertGreaterEqual(mesh.bounds[0, 1], 28 + 4.1 - 1e-6)
            self.assertLessEqual(mesh.bounds[1, 1], 95 - 4.1 + 1e-6)
        gap = (
            np.abs(meshes[0].centroid - meshes[1].centroid)
            - (meshes[0].extents + meshes[1].extents) / 2
        )
        self.assertGreaterEqual(max(gap), 9.2 - 1e-6)
        with self.assertRaises(ValueError):
            jobs.layout(items * 129, config, settings, [])

    def test_preserve_updates_only_preset_markers(self):
        original = self.root / "original.3mf"
        output = self.root / "output.3mf"
        with ZipFile(original, "w") as archive:
            archive.writestr(jobs.CONFIG, json.dumps({"wall_loops": "4"}))
            archive.writestr(jobs.CODE, b"unchanged")
            archive.writestr(jobs.CODE + ".md5", b"checksum")
        markers = ["wall_loops", "nozzle_temperature", ""]
        jobs.preserve(original, output, markers)
        with ZipFile(output) as archive:
            config = json.loads(archive.read(jobs.CONFIG))
            self.assertEqual(
                config, {"wall_loops": "4", "different_settings_to_system": markers}
            )
            self.assertEqual(archive.read(jobs.CODE), b"unchanged")
            self.assertEqual(archive.read(jobs.CODE + ".md5"), b"checksum")

    def test_modifier_is_not_flattened(self):
        path = self.root / "modifier.3mf"
        self.box.export(path)
        with ZipFile(path, "a") as z:
            z.writestr(
                "Metadata/model_settings.config",
                '<config><object><part subtype="negative_part"/></object></config>',
            )
        with self.assertRaisesRegex(ValueError, "negative volumes"):
            models.load(self.root, path.name)

    def test_sliced_input_restrictions(self):
        outside = self.root / "part.gcode"
        outside.touch()
        sub = self.root / "models"
        sub.mkdir()
        (sub / "link.gcode").symlink_to(outside)
        for name in ("../part.gcode", "link.gcode", str(outside)):
            with self.assertRaises(ValueError):
                models.model_path(sub, name, sliced=True)
        with self.assertRaises(ValueError):
            models.model_path(self.root, "part.gcode")

    def test_setting_bounds(self):
        for kwargs in (
            {"copies": 257},
            {"rotate_x": 361},
            {"nozzle_c": 400},
            {"gap_mm": 0},
            {"first_layer_bed_c": 95},
            {"travel_speed": 0},
            {"scale": float("nan")},
        ):
            with self.assertRaises(ValidationError):
                b.Settings(**kwargs)


@unittest.skipUnless(
    (b.APP / "Resources/profiles/BBL").is_dir(),
    "Requires installed Bambu Studio profiles",
)
class Profiles(unittest.TestCase):
    def test_defaults_are_compatible(self):
        for name in b.list_machines()["machines"]:
            with self.subTest(machine=name):
                settings = b.Settings(machine=name)
                config = b.presets(settings)
                for key in ("process", "filament"):
                    self.assertIn(name, config[key]["compatible_printers"])

    def test_limits_and_profile_mismatch(self):
        for kwargs in (
            {"machine": "unknown"},
            {"process": "unknown"},
            {"filament": "unknown"},
            {"nozzle_c": 300},
            {"first_layer_nozzle_c": 160},
            {"outer_wall_speed": 999},
            {"layer_height_mm": 0.55},
        ):
            with self.assertRaises(ValueError):
                b.presets(b.Settings(**kwargs))

    def test_overrides_do_not_change_next_job(self):
        defaults = b.presets(b.Settings())
        changed = b.presets(
            b.Settings(walls=7, inner_wall_speed=55, nozzle_c=212, bed_c=54)
        )
        self.assertEqual(changed["process"]["wall_loops"], "7")
        self.assertEqual(changed["process"]["inner_wall_speed"], ["55"])
        self.assertEqual(changed["filament"]["textured_plate_temp"], ["54"])
        self.assertEqual(changed["filament"]["nozzle_temperature"], ["212"])
        self.assertEqual(b.presets(b.Settings()), defaults)
