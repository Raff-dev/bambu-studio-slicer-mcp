"""Translate a packed plate into Bambu Studio's per-object CLI arguments."""

import json
import re
from pathlib import Path

import numpy as np
import trimesh

from .profiles import bed


def tower_reserve_mm(layer_height: float) -> int:
    """Reserve a rear strip for up to four slots, including the tower brim."""
    # Thin layers need a larger footprint for the same purge volume. At 0.04 mm
    # Studio's four-color PLA tower can be nearly 70 mm deep on an A1 mini.
    return 85 if layer_height < 0.08 else 60


def _update(path: Path, **values):
    profile = json.loads(path.read_text(encoding="utf-8"))
    profile.update(values)
    path.write_text(json.dumps(profile), encoding="utf-8")


def prepare(
    job: Path,
    meshes: list[trimesh.Trimesh],
    slots: list[int],
    colors: list[str],
) -> list[str]:
    """Stage each object separately. Slot numbers follow the CLI's profile order."""
    if not meshes or len(meshes) != len(slots):
        raise ValueError("Provide one filament slot per object")
    count = len(colors) or 1
    if (
        count > 4
        or any(type(slot) is not int for slot in slots)
        or set(slots) != set(range(1, count + 1))
    ):
        raise ValueError("Use 1–4 project filaments in consecutive slots starting at 1")
    if any(not re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in colors):
        raise ValueError("Use a #RRGGBB color for each filament")

    machine = json.loads((job / "machine.json").read_text(encoding="utf-8"))
    width, depth, height = bed(machine)
    if count > 1:
        process = json.loads((job / "process.json").read_text(encoding="utf-8"))
        depth -= tower_reserve_mm(float(process["layer_height"]))
    limit = np.array([width, depth, height])
    for index, mesh in enumerate(meshes, start=1):
        if mesh.is_empty or not np.isfinite(mesh.bounds).all():
            raise ValueError(f"Object {index} has invalid geometry")
        low, high = mesh.bounds
        if min(low) < -1e-6 or low[2] > 1e-6 or (high > limit + 1e-6).any():
            raise ValueError(f"Object {index} must rest within the usable build area")

    if count > 1:
        _update(
            job / "process.json",
            enable_prime_tower="1",
            wipe_tower_x=["15"],
            wipe_tower_y=[f"{depth + 8:g}"],
        )
    for slot, color in enumerate(colors, start=1):
        _update(job / f"filament{slot}.json", filament_colour=[color])

    # The Nth ID maps to the Nth file. Disable Studio's automatic placement so
    # the slicer uses the exact coordinates from the preview.
    names = [f"part{i}.stl" for i in range(1, len(meshes) + 1)]
    for mesh, name in zip(meshes, names, strict=True):
        mesh.export(job / name)
    return [
        "--load-filament-ids",
        ",".join(map(str, slots)),
        "--arrange",
        "0",
        "--orient",
        "0",
        *names,
    ]
