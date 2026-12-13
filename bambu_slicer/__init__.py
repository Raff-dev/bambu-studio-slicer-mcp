"""Stdio MCP server for the locally installed Bambu Studio."""

import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal
from zipfile import ZipFile

import trimesh
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

from .models import load

APP = Path("/Applications/BambuStudio.app/Contents")
MACHINE = "Bambu Lab A1 mini 0.4 nozzle"
mcp = FastMCP("Bambu Studio Slicer")
ROOT = None


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    process: str = "0.20mm Standard @BBL A1M"
    filament: str = "Bambu PLA Basic @BBL A1M"
    plate: Literal["Textured PEI Plate", "High Temp Plate"] = "Textured PEI Plate"
    walls: int | None = Field(None, ge=1, le=12)
    infill_percent: int | None = Field(None, ge=0, le=100)
    pattern: Literal["grid", "gyroid", "rectilinear", "cubic"] | None = None
    supports: bool | None = None
    brim_mm: int | None = Field(None, ge=0, le=15)
    scale: float = Field(1, ge=0.01, le=100)
    rotate_z: int = Field(0, ge=-360, le=360)


def profile(kind, name, depth=0):
    if depth > 20 or not name or Path(name).name != name or "\\" in name:
        raise ValueError("Invalid preset name or inheritance")
    path = APP / "Resources/profiles/BBL" / kind / (name + ".json")
    if not path.is_file():
        raise ValueError(f"Unknown {kind} preset. Check list_profiles.")
    values = json.loads(path.read_text(encoding="utf-8"))
    parent = values.pop("inherits", None)
    merged = profile(kind, parent, depth + 1) if parent else {}
    for template in values.pop("include", []):
        merged.update(profile(kind, template, depth + 1))
    return {**merged, **values}


@mcp.tool()
def list_profiles() -> dict[str, Any]:
    """List installed A1 mini 0.4 mm process and filament names for Settings."""
    base = APP / "Resources/profiles/BBL"
    if not base.is_dir():
        raise ValueError("Bambu Studio BBL profiles not found")

    def available(kind):
        names = []
        for path in (base / kind).glob("* @BBL A1M.json"):
            try:
                entry = profile(kind, path.stem)
            except ValueError:
                continue
            if (
                not entry.get("compatible_printers")
                or MACHINE in entry["compatible_printers"]
            ):
                names.append(path.stem)
        return sorted(names)

    return {
        "machine": MACHINE,
        "process": available("process"),
        "filament": available("filament"),
    }


@mcp.tool()
def inspect_model(model: str) -> dict[str, Any]:
    """Measure an STL or millimetre 3MF under the configured directory."""
    mesh = load(ROOT, model)
    return {
        "size_mm": mesh.extents.round(4).tolist(),
        "triangles": len(mesh.faces),
        "watertight": bool(mesh.is_watertight),
        "volume_mm3": round(float(mesh.volume), 3) if mesh.is_volume else None,
    }


def presets(settings):
    choices = list_profiles()
    if (
        settings.process not in choices["process"]
        or settings.filament not in choices["filament"]
    ):
        raise ValueError("Choose exact A1 mini presets from list_profiles")
    machine = profile("machine", MACHINE)
    process = profile("process", settings.process)
    filament = profile("filament", settings.filament)
    for entry in (process, filament):
        if (
            entry.get("compatible_printers")
            and MACHINE not in entry["compatible_printers"]
        ):
            raise ValueError("Incompatible printer profile")
    machine["curr_bed_type"] = settings.plate
    if settings.walls is not None:
        process["wall_loops"] = str(settings.walls)
    if settings.infill_percent is not None:
        process["sparse_infill_density"] = f"{settings.infill_percent}%"
    if settings.pattern:
        process["sparse_infill_pattern"] = settings.pattern
    if settings.supports is not None:
        process["enable_support"] = str(int(settings.supports))
    if settings.brim_mm is not None:
        process["brim_type"] = "outer_only" if settings.brim_mm else "no_brim"
        process["brim_width"] = str(settings.brim_mm)
    return {"machine": machine, "process": process, "filament": filament}


def run_slice(mesh, settings, save):
    config = presets(settings)
    if not mesh.is_watertight:
        raise ValueError("Repair the open mesh before slicing")
    mesh = mesh.copy()
    mesh.apply_translation(-mesh.bounds.mean(axis=0))
    mesh.apply_scale(settings.scale)
    mesh.apply_transform(
        trimesh.transformations.rotation_matrix(
            math.radians(settings.rotate_z), [0, 0, 1]
        )
    )
    if (mesh.extents > 180.001).any():
        raise ValueError("Model exceeds the A1 mini build volume at this scale")
    with tempfile.TemporaryDirectory(prefix="slice-") as tmp:
        job = Path(tmp)
        for key, value in config.items():
            (job / f"{key}.json").write_text(json.dumps(value), encoding="utf-8")
        mesh.export(job / "model.stl")
        args = [
            str(APP / "MacOS/BambuStudio"),
            "--load-settings",
            "machine.json;process.json",
            "--load-filaments",
            "filament.json",
            "--slice",
            "0",
            "--outputdir",
            str(job),
            "--export-3mf",
            "project.3mf",
        ]
        env = {
            k: os.environ[k]
            for k in ("PATH", "HOME", "TMPDIR", "LANG")
            if k in os.environ
        }
        try:
            proc = subprocess.run(
                [*args, "model.stl"],
                cwd=job,
                check=False,
                env=env,
                timeout=300,
                stdin=subprocess.DEVNULL,
                capture_output=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Bambu Studio exceeded five minutes") from exc
        report = job / "result.json"
        result = json.loads(report.read_text()) if report.exists() else {}
        if proc.returncode or result.get("return_code") != 0:
            raise RuntimeError(
                f"Slicing failed ({proc.returncode}): "
                + str(
                    result.get(
                        "error_string", "Check the Studio installation and model"
                    )
                )[:300]
            )
        plates = result["sliced_plates"]
        if len(plates) != 1:
            raise ValueError("Expected one build plate")
        plate = plates[0]
        if not plate.get("triangle_count") or not plate.get("filaments"):
            raise ValueError("No printable objects")
        project = job / "project.3mf"
        with ZipFile(project) as archive:
            if "Metadata/plate_1.gcode" not in archive.namelist() or archive.testzip():
                raise RuntimeError("Invalid sliced project")
        summary = {
            "seconds": round(plate["total_predication"]),
            "grams": round(sum(f["total_used_g"] for f in plate["filaments"]), 3),
            "walls": result["wall_loops"],
            "infill_percent": result["sparse_infill_density"],
            "layer_mm": round(result["layer_height"], 4),
            "warning": plate.get("warning_message", ""),
            "settings": settings.model_dump(exclude_none=True),
        }
        if save:
            folder = Path(tempfile.mkdtemp(prefix="sliced-", dir=ROOT))
            shutil.copyfile(project, folder / "project.3mf")
            summary["project"] = str((folder / "project.3mf").relative_to(ROOT))
        return summary


@mcp.tool()
def slice_model(model: str, settings: Settings | None = None) -> dict[str, Any]:
    """Slice geometry as one object and save a new 3MF. Review in Studio before printing."""
    return run_slice(load(ROOT, model), settings or Settings(), True)


@mcp.tool()
def compare_settings(
    model: str, variants: Annotated[list[Settings], Field(min_length=2, max_length=6)]
) -> list[dict[str, Any]]:
    """Estimate 2 to 6 variants in input order without saving projects."""
    mesh = load(ROOT, model)
    return [run_slice(mesh, item, False) for item in variants]


def main():
    global APP, ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--app", type=Path, default=APP.parent)
    args = parser.parse_args()
    ROOT = args.root.expanduser().resolve(strict=True)
    APP = args.app.expanduser().resolve() / "Contents"
    if not ROOT.is_dir() or ROOT == Path(ROOT.anchor):
        parser.error("Choose an existing, dedicated model directory")
    if not (APP / "MacOS/BambuStudio").is_file():
        parser.error("Pass --app pointing to BambuStudio.app")
    mcp.run(transport="stdio")
