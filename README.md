# Bambu Studio Slicer MCP

**Compare print settings in chat.** Your AI assistant uses Bambu Studio on your Mac to estimate time and filament for each option. Pick one and save a sliced 3MF.

**macOS** · **Bambu Lab A1 mini** · **0.4 mm nozzle** · No printer connection or Bambu login required

> “How much time and PLA would I save on `cube.stl` by dropping grid infill from 30% to 10%? Keep two walls.”

![Cutaways of a 20 mm cube. At 10% infill the slicer estimates 3.38 g and 18 min 41 s. At 30% it estimates 4.81 g and 19 min 27 s.](docs/cube-infill.png)

**1.43 g less PLA, just 46 seconds faster.** The illustration shows layer 50 of 100. Estimates cover the full 20 mm cube printed in PLA Basic at 0.20 mm.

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

Open `project.3mf` in Bambu Studio. **Check the settings and preview before printing.** Studio can reset overrides when switching presets. The MCP server never starts a print.

<details>
<summary><strong>Try the 20 mm cube</strong></summary>

Run this in the project folder, then try the first prompt. It leaves any existing `cube.stl` untouched.

```sh
uv run --locked --no-dev python - <<'PY'
from pathlib import Path
import trimesh

cube = trimesh.creation.box(extents=[20, 20, 20])
with (Path.home() / "BambuModels" / "cube.stl").open("xb") as file:
    file.write(cube.export(file_type="stl"))
PY
```

The example uses Bambu Studio 02.09.02.62, the 0.20 mm Standard preset and a Textured PEI Plate. Estimates vary by version and profile.

</details>

<details>
<summary><strong>Tools and settings</strong></summary>

| Tool | What you get |
| --- | --- |
| `inspect_model` | Dimensions in mm, triangle count, watertightness and volume when available |
| `list_profiles` | Installed A1 mini process and filament presets |
| `compare_settings` | Time, grams and warnings for 2–6 variants in input order. No projects saved |
| `slice_model` | One sliced project in a new `sliced-*/project.3mf` under the model folder |

Example arguments for `compare_settings`

```json
{
  "model": "cube.stl",
  "variants": [
    {"walls": 2, "pattern": "grid", "infill_percent": 10},
    {"walls": 2, "pattern": "grid", "infill_percent": 30}
  ]
}
```

For `slice_model`, pass `model` and one optional `settings` object. Use exact names from `list_profiles` for `process` and `filament`. You can also set `plate`, `supports`, `brim_mm`, `scale` and `rotate_z`. The defaults match the cube's printer, material, process and plate.

</details>

<details>
<summary><strong>What happens to my files?</strong></summary>

- Use relative paths inside a dedicated model folder. STL coordinates are in millimetres. The server accepts millimetre 3MF files and combines printable geometry into one object on one plate.
- Use simple, single-material models. Embedded G-code, painted supports and per-object settings are ignored. **Avoid negative volumes and modifiers** because they can become solid parts.
- Slicing runs locally. Your MCP client receives tool results including relative paths. The folder restriction is not an OS sandbox.
- The server accepts files up to 128 MiB and up to 128 MiB of expanded model XML. Each slicer run has a five-minute timeout.

</details>

<details>
<summary><strong>Other MCP clients and tests</strong></summary>

Use Python 3.11 or newer. For any stdio client, use the absolute path to `.venv/bin/bambu-studio-slicer-mcp` and pass `--root` followed by the absolute model directory. Use `--app` if Bambu Studio lives outside `/Applications/BambuStudio.app`.

```sh
uv sync --locked
uv run --locked python -m unittest discover
uv run --locked python tests/smoke.py
```

The smoke test starts a real MCP session, slices a generated cube in Bambu Studio and verifies its G-code.

</details>

Independent project. Bambu Studio and its presets are installed separately.
