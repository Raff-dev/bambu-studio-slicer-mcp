"""Build a single plate and invoke the installed slicer in a private directory."""

import json
import math
import os
import shutil
import subprocess
import tempfile
from copy import copy
from pathlib import Path
from zipfile import ZipFile

import trimesh
from lxml import etree

from . import assembly, geometry, preview, profiles
from .models import LIMIT

CONFIG = "Metadata/project_settings.config"
CODE = "Metadata/plate_1.gcode"


def transform(mesh, spec):
    if not mesh.is_volume:
        raise ValueError("Repair the open or inverted mesh before slicing")
    mesh = mesh.copy()
    mesh.apply_translation(-mesh.bounds.mean(axis=0))
    mesh.apply_scale(spec.scale)
    matrix = trimesh.transformations.euler_matrix(
        *map(math.radians, (spec.rotate_x, spec.rotate_y, spec.rotate_z))
    )
    return mesh.apply_transform(matrix)


def layout(items, config, settings, colors):
    machine, process = config["machine"], config["process"]
    layer_height = float(process["layer_height"])
    if (
        sum(spec.copies for _, spec in items) > 256
        or sum(len(m.faces) * s.copies for m, s in items) > 2_000_000
    ):
        raise ValueError("Use up to 256 objects and two million total triangles")
    width, depth, height = profiles.bed(machine)
    front = max(
        (float(point.split("x")[1]) for point in machine.get("bed_exclude_area", [])),
        default=0,
    )
    usable = (
        depth
        - front
        - (assembly.tower_reserve_mm(layer_height) if len(colors) > 1 else 0)
    )
    brim = (
        (settings.brim_mm + float(process.get("brim_object_gap", 0)))
        if settings.brim_mm
        else 0
    )
    inputs = [(transform(m, s), s.copies) for m, s in items]
    meshes = geometry.place(
        inputs,
        (width, usable, height),
        settings.gap_mm + 2 * brim,
        settings.margin_mm + brim,
        settings.auto_orient,
    )
    for mesh in meshes:
        mesh.apply_translation((0, front, 0))
    slots = [getattr(s, "slot", 1) for _, s in items for _ in range(s.copies)]
    return meshes, slots


def invoke(app, job, filaments, inputs):
    args = [
        str(app / "MacOS/BambuStudio"),
        "--load-settings",
        "machine.json;process.json",
        "--load-filaments",
        ";".join(filaments),
        "--slice",
        "0",
        "--outputdir",
        str(job),
        "--export-3mf",
        "project.3mf",
        *inputs,
    ]
    env = {
        k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ
    }
    try:
        proc = subprocess.run(
            args,
            cwd=job,
            check=False,
            env=env,
            timeout=300,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Bambu Studio exceeded five minutes") from exc
    report = job / "result.json"
    result = json.loads(report.read_bytes()) if report.exists() else {}
    if proc.returncode or result.get("return_code") != 0:
        raise RuntimeError(
            f"Slicing failed ({proc.returncode}): "
            + str(
                result.get(
                    "error_string", "Check Studio installation, profile and model"
                )
            )[:300]
        )
    plates = result["sliced_plates"]
    if len(plates) != 1:
        raise ValueError("Expected one build plate")
    if not plates[0].get("triangle_count") or not plates[0].get("filaments"):
        raise ValueError("No printable objects")
    return result


def _markers(app, job, filaments):
    # Studio restores unmarked fields from the system presets on project load.
    db = profiles.catalog(app)
    markers = []
    for kind, file in [
        ("process", "process.json"),
        *(("filament", f) for f in filaments),
    ]:
        actual = json.loads((job / file).read_bytes())
        base = db.get(kind, actual["name"])
        changed = {key for key, value in actual.items() if base.get(key) != value}
        markers.append(";".join(sorted(changed)))
    return [*markers, ""]  # Process, each filament, then printer.


def preserve(source, target, markers):
    """Mark intentional preset edits, keeping the G-code and its checksum intact."""
    with ZipFile(source) as src, ZipFile(target, "w") as out:
        if CODE not in src.namelist() or CONFIG not in src.namelist():
            raise RuntimeError("Invalid sliced project")
        for item in src.infolist():
            if item.filename == CONFIG:
                data = json.loads(src.read(item))
                data["different_settings_to_system"] = markers
                out.writestr(copy(item), json.dumps(data, ensure_ascii=False).encode())
            else:
                with src.open(item) as a, out.open(copy(item), "w") as b:
                    shutil.copyfileobj(a, b)
    with ZipFile(target) as archive:
        if archive.testzip():
            raise RuntimeError("Invalid sliced project")


def slice_job(app, root, config, items, settings, colors, save):
    meshes, slots = layout(items, config, settings, colors)
    with tempfile.TemporaryDirectory(prefix="slice-") as tmp:
        job = Path(tmp)
        filaments = [f"filament{i + 1}.json" for i in range(len(colors) or 1)]
        for file in ["machine.json", "process.json", *filaments]:
            key = "filament" if file in filaments else Path(file).stem
            (job / file).write_text(json.dumps(config[key]), encoding="utf-8")
        inputs = assembly.prepare(job, meshes, slots, colors)
        result = invoke(app, job, filaments, inputs)
        plate = result["sliced_plates"][0]
        if len(plate["filaments"]) != len(filaments):
            raise ValueError("Slicer did not use every requested filament")
        project = job / "project.3mf"
        summary = {
            "seconds": round(plate["total_predication"]),
            "grams": round(sum(f["total_used_g"] for f in plate["filaments"]), 3),
            "filaments": [
                {
                    "slot": f.get("id", i + 1),
                    "grams": round(f["total_used_g"], 3),
                    "model_grams": round(f["main_used_g"], 3)
                    if "main_used_g" in f
                    else None,
                }
                for i, f in enumerate(plate["filaments"])
            ],
            "objects": len(meshes),
            "filament_changes": plate.get("filament_change_times"),
            "walls": result["wall_loops"],
            "infill_percent": result["sparse_infill_density"],
            "layer_mm": round(result["layer_height"], 4),
            "warning": plate.get("warning_message", ""),
            "settings": {
                **settings.model_dump(exclude_none=True),
                "process": config["process"]["name"],
                "filament": config["filament"]["name"],
            },
        }
        if all("main_used_g" in f for f in plate["filaments"]):
            model_grams = sum(f["main_used_g"] for f in plate["filaments"])
            summary["model_grams"] = round(model_grams, 3)
            summary["extra_grams"] = round(
                sum(f["total_used_g"] for f in plate["filaments"]) - model_grams, 3
            )
        with ZipFile(project) as archive:
            metadata = etree.fromstring(
                archive.read("Metadata/model_settings.config"),
                etree.XMLParser(
                    resolve_entities=False, no_network=True, load_dtd=False
                ),
            )
            if len(metadata.findall("object")) != len(meshes):
                raise ValueError(
                    "Sliced project object count differs from the packed plate"
                )
            expanded = archive.getinfo(CODE).file_size
        if max(project.stat().st_size, expanded) <= LIMIT:
            try:
                info = preview.report(project)
                summary.update(
                    {
                        key: info[key]
                        for key in (
                            "layers",
                            "warnings",
                            "support_layers",
                            "overhang_layers",
                            "bridge_layers",
                        )
                    }
                )
            except ValueError:
                summary["warnings"] = [
                    "No supported layer annotations. Review in Studio."
                ]
        else:
            summary["warnings"] = [
                "G-code too large for inline analysis. Review in Studio."
            ]
        if save:
            output = job / "marked.3mf"
            preserve(project, output, _markers(app, job, filaments))
            folder = Path(tempfile.mkdtemp(prefix="sliced-", dir=root))
            shutil.copyfile(output, folder / "project.3mf")
            summary["project"] = str((folder / "project.3mf").relative_to(root))
            summary["placement"] = [
                {"slot": slot, "bounds_mm": m.bounds.round(3).tolist()}
                for m, slot in zip(meshes, slots, strict=True)
            ]
            summary["colors"] = colors
        return summary
