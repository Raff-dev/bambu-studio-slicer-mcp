# Bambu Studio Slicer MCP

**How much plastic will this use?** Ask in chat. Compare settings, arrange a plate and see the actual extrusion paths before you print. Bambu Studio slices locally on your Mac.

**macOS** · No printer connection or Bambu login required · [Get started with Codex](#get-started-with-codex) · [Shelf showcase](#forma-2--organic-trophy-shelves)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/cube-infill.png">
  <img src="docs/ai-chat.gif" width="960" alt="Example AI chat comparing a 20 mm cube with two walls. At 30% grid infill the estimate is 4.81 g and 19m 27s. At 10% it is 3.38 g and 18m 41s. The assistant saves the 10% project locally.">
</picture>

**1.43 g less PLA, 46 seconds faster.** This example chat uses real Bambu Studio estimates for a 20 mm cube on an A1 mini. [Compare the two cutaways](docs/cube-infill.png)

## Forma 2 · organic trophy shelves

> “Can I print all four shelves on an A1 mini? How much PLA should I set aside?”

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/forma-mounted.png">
  <img src="docs/forma-assembly.webp" width="1060" alt="Blender animation of four branching shelf frames. The trays lift off to reveal the mounting pegs, then settle back into place.">
</picture>

**Four print jobs, about 378 g of PLA and 18 h 46 min.** Each frame plate fits one large and one small frame. Print the tray pair twice to complete the set. [See the shelves on the trophy wall](docs/forma-mounted.png)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/forma-layer-720.png">
  <img src="docs/forma-toolpaths.gif" width="960" alt="Replay of 782 layers for the Crown and Fan frames. The left view builds the frames. The right view shows the matching toolpaths with tree supports in purple.">
</picture>

The replay follows the first plate’s G-code. Purple marks temporary supports. [Look inside the four walls at layer 720](docs/forma-layer-720.png) to see the 18% gyroid infill.

<details>
<summary>Print estimates by plate</summary>

| Plate | Runs | PLA per run | Time per run |
| --- | ---: | ---: | ---: |
| Crown + Fan frames | 1 | 112.36 g | 6h 32m 49s |
| Braid + Loop frames | 1 | 114.01 g | 6h 42m 50s |
| Large + small trays | 2 | 75.76 g | 2h 45m 11s |

Bambu Studio estimates for PLA Basic, a 0.4 mm nozzle and 0.16 mm layers. The assembly and wall views are Blender renders. The replay is sped up.

</details>

## Preview a layer in chat

> “Are the spacers solid? Show me layer 26.”

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/spacers.png">
  <img src="docs/layer-replay.gif" width="960" alt="Replay of 78 sliced layers building three clips, three pins and two spacers. Layer 26 slows down to show orange grid infill between the turquoise walls.">
</picture>

**Four walls and 25% grid infill.** This replay follows the extrusion paths in the G-code. Ask for any layer in chat to see a still like [layer 26 at 5.2 mm](docs/spacers.png).

## Pack a plate

> “Fit 20 pins and 15 spacers on one plate. How much extra PLA would a second color use?”

![Layer 12 of 40 at 2.4 mm. Two rows of ten pins above three rows of five spacers, automatically arranged on one plate.](docs/layer.png)

**All 35 parts fit on an A1 mini.** Printing the pins in a second color adds about **14.4 g of PLA** for flushing and the prime tower.

<details>
<summary>Compare time and filament for both versions</summary>

| Same 35 parts | Total PLA | Estimated time |
| --- | ---: | ---: |
| One color | 11.99 g | 39m 49s |
| Two colors | 26.41 g | 1h 42m 48s |

The parts use about 12 g either way. Both versions use three walls, 15% grid infill and no brim. The preview colors indicate path types.

</details>

## Get started with Codex

Install [Bambu Studio](https://bambulab.com/en/download/studio), [uv](https://docs.astral.sh/uv/) and [Codex CLI](https://github.com/openai/codex). Run once in Terminal.

```sh
git clone https://github.com/Raff-dev/bambu-studio-slicer-mcp.git
cd bambu-studio-slicer-mcp
uv sync --locked --no-dev
mkdir -p "$HOME/BambuModels"
codex mcp add bambu-slicer -- \
  "$PWD/.venv/bin/bambu-studio-slicer-mcp" --root "$HOME/BambuModels"
```

Keep the project folder in place. Put a trusted STL in `~/BambuModels` and start a new chat. Replace `bracket.stl` with your filename.

> “Check that `bracket.stl` is watertight. Compare grid and gyroid at 20% infill. Save the faster one.”

Open the saved `project.3mf` in Bambu Studio. It includes the chosen settings. **Review the plate, profile and filament mapping before printing.** The server never starts a print.

<details>
<summary><strong>Try the 20 mm cube</strong></summary>

Run this in the project folder. It leaves any existing `cube.stl` untouched.

```sh
uv run --locked --no-dev python - <<'PY'
from pathlib import Path
import trimesh

cube = trimesh.creation.box(extents=[20, 20, 20])
with (Path.home() / "BambuModels" / "cube.stl").open("xb") as file:
    file.write(cube.export(file_type="stl"))
PY
```

> “Compare 30% and 10% grid infill on `cube.stl`. Keep two walls. How much PLA can I save?”

The demo uses Bambu Studio 02.09.02.62, an A1 mini with a 0.4 mm nozzle, PLA Basic, the 0.20 mm Standard preset and a Textured PEI Plate. Estimates vary by version and profile.

</details>

<details>
<summary><strong>Tools and settings</strong></summary>

| Tool | What you get |
| --- | --- |
| `inspect_model` | Dimensions, volume, watertightness, round through-holes, thin walls and overhangs |
| `list_machines` · `list_profiles` | Printer and nozzle names, build volume, layer limits and compatible presets |
| `compare_settings` | Time, grams and warnings for 2–6 variants without saving projects |
| `slice_model` · `slice_plate` | One model or a mix of parts, packed and saved in a new `sliced-*/project.3mf` |
| `analyze_gcode` | Estimates and counts of layers with supports, bridges and overhangs |
| `preview_layer` | A PNG of model paths for the requested layer, starting at 1. Defaults to the middle |

**Try a mixed plate** with `slice_plate`

```json
{
  "parts": [
    {"model": "pin.stl", "copies": 20, "slot": 2},
    {"model": "spacer.stl", "copies": 15, "slot": 1}
  ],
  "colors": ["#EEAA22", "#335577"],
  "settings": {"walls": 3, "infill_percent": 15, "pattern": "grid", "brim_mm": 0}
}
```

Omit `colors` and `slot` for one filament. Assign up to four colors of the same material by object. Slot numbers refer to the project. Map them to physical AMS slots in Studio.

</details>

<details>
<summary><strong>Fine-tune a print</strong></summary>

The default is an A1 mini with a 0.4 mm nozzle and Textured PEI Plate. Pick a `machine` from `list_machines`, then use `list_profiles(machine)` to check the defaults or choose a compatible `process` and `filament`.

| Control | Settings |
| --- | --- |
| Per model | `scale`, `rotate_x`, `rotate_y`, `rotate_z` in degrees, `copies` |
| Placement | `auto_orient`, `margin_mm`, `gap_mm` |
| Structure | `layer_height_mm`, `walls`, `infill_percent`, `pattern`, `supports`, `brim_mm` |
| Temperature (°C) | `plate`, `nozzle_c`, `bed_c`, `first_layer_nozzle_c`, `first_layer_bed_c` |
| Speed (mm/s) | `initial_layer_speed`, `outer_wall_speed`, `inner_wall_speed`, `sparse_infill_speed`, `top_surface_speed`, `travel_speed` |

For `slice_model`, pass `model` and a single `settings` object. For `compare_settings`, pass `model` and a list of settings in `variants`. For `slice_plate`, put transforms and copies on each part. Explicit bed temperatures are limited to 20–80 °C. First-layer temperatures have separate controls.

</details>

<details>
<summary><strong>File handling and limits</strong></summary>

- Use relative paths inside a dedicated model folder. STL coordinates are in millimetres. The server accepts millimetre 3MF files and combines printable geometry into one object on one plate.
- Slice trusted plain solids. Imported profiles, paint and G-code are ignored when slicing. Export models without modifiers or negative volumes.
- Hole detection covers round through-bores along X, Y and Z. Wall thickness is sampled. Warnings are estimates.
- One plate fits up to 256 objects and two million triangles. Packing uses rectangular bounds and may rotate parts 90° in the plane. Auto orientation tries six faces. Review supports, automatic brims and tower clearance in Studio.
- Layer tools read a single sliced 3MF or annotated Bambu `.gcode`. The top view omits travel and purge moves.
- Slicing runs locally. Your MCP client receives tool results including relative paths. The folder restriction is not an OS sandbox.
- The server accepts files up to 128 MiB and up to 128 MiB of expanded model XML or G-code. Each slicer run has a five-minute timeout.

</details>

<details>
<summary><strong>Other MCP clients and tests</strong></summary>

Use Python 3.11 or newer. For any stdio client, use the absolute path to `.venv/bin/bambu-studio-slicer-mcp` and pass `--root` followed by the absolute model directory. Use `--app` if Bambu Studio lives outside `/Applications/BambuStudio.app`.

```sh
uv sync --locked
uv run --locked python -m unittest discover
uv run --locked python tests/smoke.py
```

The smoke test exercises all eight tools, reopens generated projects and checks the resulting G-code. Run `uv run --locked python -m tests.matrix` to slice a test block for each installed printer/nozzle combination.

</details>

Independent project. Bambu Studio and its presets are installed separately.
