import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh

from bambu_slicer.assembly import prepare


class Assembly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        machine = {
            "printable_area": ["0x0", "180x0", "180x180", "0x180"],
            "printable_height": "180",
        }
        (self.job / "machine.json").write_text(json.dumps(machine))
        (self.job / "process.json").write_text(
            '{"wall_loops":"3","layer_height":"0.2"}'
        )
        for slot in (1, 2):
            (self.job / f"filament{slot}.json").write_text('{"filament_type":["PLA"]}')
        self.meshes = [
            trimesh.creation.box([16, 16, 6]).apply_translation([x, 66, 3])
            for x in (45, 78)
        ]
        self.colors = ["#2299FF", "#FF1100"]

    def read(self, name):
        return json.loads((self.job / f"{name}.json").read_text())

    def test_reverse_mapping_keeps_file_order_and_coordinates(self):
        args = prepare(self.job, self.meshes, [2, 1], self.colors)
        self.assertEqual(args[:2], ["--load-filament-ids", "2,1"])
        for flag in ("--arrange", "--orient"):
            self.assertEqual(args[args.index(flag) + 1], "0")
        for name, mesh in zip(args[-2:], self.meshes, strict=True):
            self.assertEqual(Path(name).name, name)
            np.testing.assert_allclose(
                trimesh.load_mesh(self.job / name).bounds, mesh.bounds
            )
        for slot, color in enumerate(self.colors, start=1):
            profile = self.read(f"filament{slot}")
            self.assertEqual(profile["filament_colour"], [color])
            self.assertEqual(profile["filament_type"], ["PLA"])
        process = self.read("process")
        self.assertEqual(process["wall_loops"], "3")
        self.assertEqual(process["enable_prime_tower"], "1")
        self.assertEqual(process["wipe_tower_y"], ["128"])

    def test_thin_layers_reserve_more_space_for_the_tower(self):
        (self.job / "process.json").write_text('{"layer_height":"0.04"}')
        prepare(self.job, self.meshes, [1, 2], self.colors)
        self.assertEqual(self.read("process")["wipe_tower_y"], ["103"])
        self.meshes[0].apply_translation([0, 25, 0])
        with self.assertRaises(ValueError):
            prepare(self.job, self.meshes, [1, 2], self.colors)

    def test_single_slot_keeps_defaults_and_full_bed(self):
        self.meshes[0].apply_translation([0, 85, 0])
        args = prepare(self.job, self.meshes, [1, 1], [])
        self.assertEqual(args[1], "1,1")
        self.assertEqual(
            self.read("process"), {"wall_loops": "3", "layer_height": "0.2"}
        )
        self.assertNotIn("filament_colour", self.read("filament1"))

    def test_rejects_mismatched_slots_and_colors(self):
        for slots, colors in (
            ([1], []),
            ([0, 1], []),
            ([1, 3], self.colors),
            ([1, 1], self.colors),
            ([1, 2], []),
            ([1, 2], ["#ABCD", "#000000"]),
        ):
            with (
                self.subTest(slots=slots, colors=colors),
                self.assertRaises(ValueError),
            ):
                prepare(self.job, self.meshes, slots, colors)
        self.assertFalse(list(self.job.glob("*.stl")))

    def test_rejects_off_plate_and_prime_tower_intrusion(self):
        for offset in ([0, 50, 0], [130, 0, 0], [-60, 0, 0], [0, 0, 1], [0, 0, -1]):
            meshes = [self.meshes[0].copy().apply_translation(offset), self.meshes[1]]
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                prepare(self.job, meshes, [1, 2], self.colors)
