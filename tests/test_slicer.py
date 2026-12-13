import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import trimesh
from pydantic import ValidationError

import bambu_slicer as b


class Models(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "models"
        self.root.mkdir()
        root = patch.object(b, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        self.cube = trimesh.creation.box(extents=[20, 20, 20])
        self.cube.export(self.root / "cube.stl")

    def test_cube(self):
        info = b.inspect_model("cube.stl")
        self.assertTrue(info["watertight"])
        self.assertEqual(info["volume_mm3"], 8000)
        self.assertEqual(info["size_mm"], [20, 20, 20])

    def test_3mf(self):
        self.cube.export(self.root / "cube.3mf")
        self.assertEqual(b.inspect_model("cube.3mf")["volume_mm3"], 8000)

    def test_path_escape(self):
        self.cube.export(self.root.parent / "outside.stl")
        (self.root / "link.stl").symlink_to(self.root.parent / "outside.stl")
        for path in [
            "../outside.stl",
            "link.stl",
            str(self.root / "cube.stl"),
            "file.txt",
        ]:
            with self.assertRaises(ValueError):
                b.inspect_model(path)

    def test_invalid_archive(self):
        with ZipFile(self.root / "bad.3mf", "w") as archive:
            archive.writestr("3D/3dmodel.model", '<model unit="inch"/>')
        with self.assertRaises(ValueError):
            b.inspect_model("bad.3mf")

    def test_bounds(self):
        for args in [
            {"walls": 0},
            {"infill_percent": 101},
            {"command": "invalid"},
            {"scale": -2},
            {"pattern": "unknown"},
        ]:
            with self.assertRaises(ValidationError):
                b.Settings(**args)

    def test_preset_escape(self):
        with self.assertRaises(ValueError):
            b.profile("machine", "../outside")

    def test_no_slice_open_mesh(self):
        self.cube.update_faces(list(range(10)))
        with patch.object(b, "presets", return_value={}), self.assertRaises(ValueError):
            b.run_slice(self.cube, b.Settings(), False)
