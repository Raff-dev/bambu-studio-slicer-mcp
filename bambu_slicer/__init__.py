"""Stdio MCP server for the locally installed Bambu Studio."""

import argparse
import base64
import json
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent
from pydantic import Field

from . import geometry, jobs, preview, profiles
from .models import load, model_path
from .profiles import MACHINE
from .settings import Color, Part, PlateSettings, Settings

APP = Path("/Applications/BambuStudio.app/Contents")
mcp = FastMCP("Bambu Studio Slicer")
ROOT = None


def profile(kind, name):
    return profiles.catalog(APP).get(kind, name)


@mcp.tool()
def list_machines() -> dict[str, Any]:
    """List installed Bambu printer/nozzle presets. Pass an exact name to list_profiles."""
    db = profiles.catalog(APP)
    return {"default": MACHINE, "machines": sorted(db.choices)}


@mcp.tool()
def list_profiles(machine: str = MACHINE) -> dict[str, Any]:
    """Find build dimensions, layer limits and compatible system profiles for a printer and nozzle."""
    return profiles.catalog(APP).options(machine)


@mcp.tool()
def inspect_model(
    model: str, nozzle_mm: Annotated[float, Field(ge=0.1, le=2)] = 0.4
) -> dict[str, Any]:
    """Inspect a relative STL or millimetre 3MF. Through-bores are axis-aligned and wall thickness is sampled."""
    mesh = load(ROOT, model)
    return {
        "size_mm": mesh.extents.round(4).tolist(),
        "triangles": len(mesh.faces),
        "watertight": bool(mesh.is_watertight),
        "volume_mm3": round(float(mesh.volume), 3) if mesh.is_volume else None,
        **geometry.analyze(mesh, nozzle_mm),
    }


def presets(settings):
    return profiles.configure(APP, settings)


def run_slice(mesh, settings, save):
    if not mesh.is_watertight:
        raise ValueError("Repair the open mesh before slicing")
    return jobs.slice_job(
        APP, ROOT, presets(settings), [(mesh, settings)], settings, [], save
    )


@mcp.tool()
def slice_model(model: str, settings: Settings | None = None) -> dict[str, Any]:
    """Slice one model, optionally repeated. Save a new 3MF for review in Studio. Speeds in mm/s."""
    return run_slice(load(ROOT, model), settings or Settings(), True)


@mcp.tool()
def slice_plate(
    parts: Annotated[list[Part], Field(min_length=1, max_length=256)],
    settings: PlateSettings | None = None,
    colors: Annotated[list[Color], Field(max_length=4)] | None = None,
) -> dict[str, Any]:
    """Pack and slice relative STL/3MF files on one plate. Use each #RRGGBB slot (1-based) for one material in up to four colors. Verify AMS mapping in Studio."""
    settings = settings or PlateSettings()
    config = presets(settings)
    items = []
    remaining = 2_000_000
    for part in parts:
        mesh = load(ROOT, part.model)
        remaining -= len(mesh.faces) * part.copies
        if remaining < 0:
            raise ValueError("Use up to two million total triangles")
        items.append((mesh, part))
    return jobs.slice_job(APP, ROOT, config, items, settings, colors or [], True)


@mcp.tool()
def compare_settings(
    model: str, variants: Annotated[list[Settings], Field(min_length=2, max_length=6)]
) -> list[dict[str, Any]]:
    """Estimate 2 to 6 variants in input order without saving projects."""
    mesh = load(ROOT, model)
    return [run_slice(mesh, item, False) for item in variants]


@mcp.tool()
def analyze_gcode(project: str) -> dict[str, Any]:
    """Read estimates, feature counts and warnings from a relative sliced 3MF or Bambu G-code path."""
    return preview.report(model_path(ROOT, project, sliced=True))


@mcp.tool(structured_output=False)
def preview_layer(
    project: str, layer: Annotated[int, Field(ge=1)] | None = None
) -> list[TextContent | ImageContent]:
    """Show annotated extrusion paths as PNG for a one-based layer, defaulting to the middle."""
    data, png = preview.preview(model_path(ROOT, project, sliced=True), layer)
    return [
        TextContent(type="text", text=json.dumps(data)),
        ImageContent(
            type="image", mimeType="image/png", data=base64.b64encode(png).decode()
        ),
    ]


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
