"""Exercise the default local slice for every installed system printer/nozzle."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import trimesh

import bambu_slicer as b


def check(machine):
    try:
        cube = trimesh.creation.box(extents=[12, 12, 4])
        model = b.run_slice(cube, b.Settings(machine=machine), True)
        with ZipFile(b.ROOT / model["project"]) as z:
            p = json.loads(z.read("Metadata/project_settings.config"))
            assert p["printer_settings_id"] == machine, p["printer_settings_id"]
            assert p["print_settings_id"] == model["settings"]["process"]
            assert p["filament_settings_id"] == [model["settings"]["filament"]]
        assert model["layers"] > 0 and model["grams"] > 0 and model["seconds"] > 0
        print("OK", machine, flush=True)
        return True
    except (AssertionError, KeyError, ValueError, RuntimeError, OSError) as exc:
        print("FAIL", machine, repr(exc), flush=True)
        return False


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
        b.ROOT = Path(tmp)
        machines = b.list_machines()["machines"]
        passed = sum(pool.map(check, machines))
        print(f"{passed}/{len(machines)} local slices verified")
        assert passed == len(machines) > 0
