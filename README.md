# Bambu Studio Slicer MCP

A local stdio server for measuring meshes, comparing print settings and producing sliced 3MF projects on macOS. Uses the installed Bambu Studio CLI and its bundled presets. Tested with Bambu Studio 02.09.02.62, A1 mini, 0.4 mm nozzle and PLA Basic.

## Setup

Install [Bambu Studio](https://bambulab.com/en/download/studio), [uv](https://docs.astral.sh/uv/) and a compatible MCP client. The server requires Python 3.11 or newer. Run the following in a terminal with Codex CLI installed.

```sh
git clone https://github.com/Raff-dev/bambu-studio-slicer-mcp.git
cd bambu-studio-slicer-mcp
uv sync --locked --no-dev
mkdir -p "$HOME/BambuModels"
codex mcp add bambu-slicer -- "$PWD/.venv/bin/bambu-studio-slicer-mcp" --root "$HOME/BambuModels"
```

Keep the checkout in place. Start a new client session. For other stdio clients, use the same executable with an absolute directory after `--root`. The app defaults to `/Applications/BambuStudio.app`. Override it with `--app /path/to/BambuStudio.app` if needed.

## Example

Put a trusted file named `bracket.stl` in the model directory. Ask your client to inspect it, compare two settings and save the lighter variant. A call to `compare_settings` takes these arguments:

```json
{
  "model": "bracket.stl",
  "variants": [
    {"walls": 3, "infill_percent": 15, "pattern": "gyroid"},
    {"walls": 4, "infill_percent": 25, "pattern": "grid"}
  ]
}
```

| Tool | Result |
| --- | --- |
| `list_profiles` | Installed A1 mini 0.4 mm process and filament preset names |
| `inspect_model` | Bounding dimensions in mm, triangle count, watertightness and volume when available |
| `compare_settings` | Estimates for 2–6 variants in input order. Temporary jobs are removed |
| `slice_model` | Estimated seconds, grams, settings, warnings and a relative path to a fresh `sliced-*/project.3mf` |

For `slice_model`, pass `model` and optionally a single `settings` object. Choose `process` for layer height and `filament` from the exact profile names. Defaults are 0.20 mm Standard, Bambu PLA Basic and Textured PEI Plate. Other options include `plate`, `supports`, `brim_mm`, `scale` (factor) and `rotate_z` (degrees). Check the MCP schema for ranges. Confirm material, nozzle and plate compatibility yourself.

## Boundaries

- Only relative STL and millimetre 3MF paths inside the configured root are accepted. STL coordinates are interpreted as millimetres. Use trusted inputs in a dedicated local directory. This is a path restriction, not an OS sandbox.
- Use one plate of positive geometry. 3MF printable build items are combined as one mesh, preserving their relative positions. Embedded G-code, materials, painted supports, modifiers and per-object settings are not applied. Negative or modifier volumes may become solid geometry. Avoid such projects. Input and expanded model XML limits are 128 MiB each.
- The server exposes no printer controls, network listener or credential options. Each CLI job has a five-minute timeout. Estimates can change when Studio adapts a project or slices again. Check the preview and settings before printing.
- The client sees tool results, including relative paths. Keep generated projects private if the models or their metadata are sensitive.
- Independent project. Bambu Studio and vendor presets are installed separately.

## Verification

```sh
uv sync --locked
uv run --locked python -m unittest discover
uv run --locked python tests/smoke.py
```

The smoke test needs Bambu Studio on macOS. It starts the MCP server over stdio, generates a cube locally, compares two slices and checks the exported G-code. No printer connection is needed.
