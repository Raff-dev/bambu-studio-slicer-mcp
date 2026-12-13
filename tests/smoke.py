"""End-to-end check using the installed CLI and a generated cube."""

import asyncio
import tempfile
from pathlib import Path
from zipfile import ZipFile

import trimesh
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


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
        }

        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.isError, result.content
            return result.structuredContent

        model = "cube.stl"
        print(len((await call("list_profiles"))["filament"]), "filament profiles")
        assert (await call("inspect_model", model=model))["volume_mm3"] == 8000
        assert (await client.call_tool("inspect_model", {"model": "../x.stl"})).isError
        variants = [
            {"walls": 2, "infill_percent": 10},
            {"walls": 4, "infill_percent": 25},
        ]
        rows = (await call("compare_settings", model=model, variants=variants))[
            "result"
        ]
        assert rows[0]["grams"] < rows[1]["grams"]
        assert len(list(root.iterdir())) == 1
        print("Comparison (g)", [r["grams"] for r in rows])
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
            },
        )
        path = root / result["project"]
        assert path.is_file() and result["walls"] == 3
        with ZipFile(path) as archive:
            code = archive.read("Metadata/plate_1.gcode")
            for setting in (
                b"sparse_infill_pattern = gyroid",
                b"brim_width = 3",
                b"enable_support = 1",
                b"max_z_height: 16.00",
            ):
                assert setting in code, setting
        print("Export verified", result["grams"], "g")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(run(Path(tmp)))
