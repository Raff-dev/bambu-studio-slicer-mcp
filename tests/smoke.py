"""Verify the eight MCP tools against the installed macOS slicer."""

import asyncio
import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

import trimesh
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

STUDIO = "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"


def reopen(path):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [STUDIO, "--slice", "0", "--outputdir", tmp, str(path)],
            cwd=tmp,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=300,
        )
        return (Path(tmp) / "plate_1.gcode").read_bytes()


async def run(root):
    trimesh.creation.box(extents=[20, 20, 20]).export(root / "cube.stl")
    params = StdioServerParameters(
        command="bambu-studio-slicer-mcp", args=["--root", str(root)]
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == {
            "inspect_model",
            "slice_model",
            "list_profiles",
            "compare_settings",
            "slice_plate",
            "list_machines",
            "analyze_gcode",
            "preview_layer",
        }, tools

        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.isError, result.content
            return result.structuredContent

        model = "cube.stl"
        printers = await call("list_machines")
        assert printers["default"] in printers["machines"]
        print(len((await call("list_profiles"))["filament"]), "filament profiles")
        assert (await call("inspect_model", model=model))["volume_mm3"] == 8000
        assert (await client.call_tool("inspect_model", {"model": "../x.stl"})).isError
        variants = [
            {"walls": 2, "infill_percent": 10, "pattern": "grid"},
            {"walls": 2, "infill_percent": 30, "pattern": "grid"},
        ]
        rows = (await call("compare_settings", model=model, variants=variants))[
            "result"
        ]
        assert rows[0]["grams"] < rows[1]["grams"]
        assert len(list(root.iterdir())) == 1
        print("Comparison (g, s)", [(r["grams"], r["seconds"]) for r in rows])
        result = await call(
            "slice_model",
            model=model,
            settings={
                "walls": 3,
                "pattern": "gyroid",
                "scale": 0.8,
                "rotate_z": 30,
                "supports": True,
                "brim_mm": 3,
                "outer_wall_speed": 110,
                "nozzle_c": 215,
                "first_layer_nozzle_c": 225,
                "bed_c": 58,
                "first_layer_bed_c": 62,
                "layer_height_mm": 0.16,
                "infill_percent": 25,
            },
        )
        path = root / result["project"]
        assert path.is_file() and result["walls"] == 3
        with ZipFile(path) as archive:
            code = archive.read("Metadata/plate_1.gcode")
            config = json.loads(archive.read("Metadata/project_settings.config"))
            process, filament, machine = config["different_settings_to_system"]
            assert (
                "wall_loops" in process
                and "nozzle_temperature" in filament
                and not machine
            )
        for data in (code, reopen(path)):
            for setting in (
                b"sparse_infill_pattern = gyroid",
                b"sparse_infill_density = 25%",
                b"wall_loops = 3",
                b"brim_width = 3",
                b"enable_support = 1",
                b"outer_wall_speed = 110",
                b"layer_height = 0.16",
                b"nozzle_temperature = 215",
                b"nozzle_temperature_initial_layer = 225",
                b"textured_plate_temp = 58",
                b"textured_plate_temp_initial_layer = 62",
            ):
                assert setting in data, setting
        print("Export and reslice verified", result["grams"], "g")
        info = await call("analyze_gcode", project=result["project"])
        assert info["layers"] == result["layers"] and info["infill_percent"] == 25
        layer = await client.call_tool(
            "preview_layer", {"project": result["project"], "layer": 25}
        )
        assert not layer.isError, layer.content
        description, image = layer.content
        assert json.loads(description.text)["layer"] == 25
        assert image.mimeType == "image/png" and base64.b64decode(
            image.data
        ).startswith(b"\x89PNG")
        print("Layer PNG verified")
        trimesh.creation.box([6, 8, 2]).export(root / "clip.stl")
        colors = ["#2277EE", "#EE7722"]
        plate = await call(
            "slice_plate",
            parts=[
                {"model": model, "copies": 2, "scale": 0.5, "slot": 2},
                {"model": "clip.stl", "rotate_x": 90, "rotate_y": 90, "slot": 1},
            ],
            colors=colors,
            settings={"brim_mm": 0},
        )
        assert plate["objects"] == 3 and len(plate["filaments"]) == 2
        path = root / plate["project"]
        with ZipFile(path) as z:
            code = z.read("Metadata/plate_1.gcode")
            cfg = json.loads(z.read("Metadata/project_settings.config"))
            assert cfg["filament_colour"] == colors, cfg["filament_colour"]
            assert len(cfg["different_settings_to_system"]) == 4
        for data in (code, reopen(path)):
            assert all(
                re.search(b"^T" + n + rb"\s", data, re.MULTILINE) for n in (b"0", b"1")
            )
        print(
            "Mixed plate, copies and two filament slots verified", plate["grams"], "g"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(run(Path(tmp)))
