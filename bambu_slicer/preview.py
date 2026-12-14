"""Read Bambu Studio's annotated extrusion paths without invoking the printer."""

import math
import re
from collections import Counter
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from PIL import Image, ImageDraw, ImageFont

from .models import LIMIT


def _read(path):
    if path.suffix.lower() not in {".gcode", ".3mf"}:
        raise ValueError("Select a sliced 3MF or Bambu Studio G-code")
    if path.stat().st_size > LIMIT:
        raise ValueError("File exceeds 128 MiB")
    if path.suffix.lower() == ".gcode":
        return path.read_bytes()
    try:
        with ZipFile(path) as archive:
            plates = [
                m for m in archive.infolist() if m.filename.lower().endswith(".gcode")
            ]
            if (
                len(plates) != 1
                or plates[0].filename.lower() != "metadata/plate_1.gcode"
            ):
                raise ValueError(
                    "Expected a single sliced plate with Metadata/plate_1.gcode"
                )
            if plates[0].file_size > LIMIT:
                raise ValueError("Expanded G-code exceeds 128 MiB")
            return archive.read(plates[0])
    except (BadZipFile, RuntimeError) as exc:
        raise ValueError("Cannot read the sliced 3MF") from exc


# Explicitly exclude custom sequences, flush lines, purge towers and unknown roles.
_ROLES = {
    "Walls": ("Inner wall", "Outer wall", "External perimeter", "Perimeter"),
    "Infill": ("Sparse infill", "Internal infill"),
    "Solid": (
        "Internal solid infill",
        "Solid infill",
        "Gap infill",
        "Floating vertical shell",
        "Bottom surface",
        "Top surface",
        "Ironing",
    ),
    "Support": (
        "Support",
        "Support interface",
        "Support transition",
        "Support material",
        "Support material interface",
        "Support base",
    ),
    "Bridge": ("Bridge", "Internal Bridge", "Internal bridge", "Bridge infill"),
    "Overhang": ("Overhang wall", "Overhang perimeter"),
    "Adhesion": ("Brim", "Skirt", "Skirt/Brim"),
}
_PALETTE = {
    "Walls": "#65daca",
    "Infill": "#ffb460",
    "Solid": "#759cf8",
    "Support": "#dca0ff",
    "Bridge": "#fa7e83",
    "Overhang": "#ff729f",
    "Adhesion": "#c5d887",
}
_GROUP = {role: key for key, roles in _ROLES.items() for role in roles}


def _header(data):
    header = (
        data[:1_000_000].partition(b"; CONFIG_BLOCK_END")[0].decode("utf-8", "replace")
    )

    def field(name):
        match = re.search(
            r"^; " + re.escape(name) + r" ?[:=] ?([^\r\n]{1,160})\r?$",
            header,
            re.MULTILINE,
        )
        return match[1].strip() if match else ""

    def parse(value):
        value = value.strip().rstrip("%")
        if re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]+)?", value):
            return float(value)
        return None

    def number(name):
        return parse(field(name))

    weights = [parse(v) for v in field("total filament weight [g]").split(",")]
    known = all(v is not None for v in weights)
    nozzles = [parse(v) for v in field("nozzle_diameter").split(",")]
    estimate = re.search(r"total estimated time: ([0-9dhms ]{1,60})", header)
    elapsed = None
    if estimate:
        units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
        elapsed = sum(
            int(n) * units[u] for n, u in re.findall(r"(\d+)([dhms])", estimate[1])
        )
    return {
        "machine": field("printer_model"),
        "nozzle_mm": nozzles[0] if len(set(nozzles)) == 1 else None,
        "filament": field("filament_type"),
        "seconds": elapsed,
        "grams": round(sum(weights), 4) if known else None,
        "grams_by_slot": weights if known else [],
        "walls": number("wall_loops"),
        "infill_percent": number("sparse_infill_density"),
        "pattern": field("sparse_infill_pattern"),
    }


def _summary(data):
    result = _header(data)
    layers = 0
    tagged = set()
    roles = Counter()
    for line in BytesIO(data):
        if line.startswith(b"; Z_HEIGHT:"):
            layers += 1
            if layers > 100_000:
                raise ValueError("Too many layer markers")
            tagged.clear()
        elif layers and line.startswith(b"; FEATURE: "):
            name = line[11:80].strip().decode("ascii", "ignore")
            if name in _GROUP and _GROUP[name] not in tagged:
                tagged.add(_GROUP[name])
                roles[_GROUP[name]] += 1
    if not layers or not roles:
        raise ValueError("Expected Bambu Studio Z_HEIGHT and FEATURE annotations")
    warnings = []
    if roles["Overhang"] and not roles["Support"]:
        warnings.append(
            "Overhang paths with no support paths detected. Inspect steep regions."
        )
    if roles["Bridge"]:
        warnings.append("Bridge paths detected. Review unsupported spans.")
    return {
        **result,
        "layers": layers,
        "features": sorted(roles),
        "support_layers": roles["Support"],
        "overhang_layers": roles["Overhang"],
        "bridge_layers": roles["Bridge"],
        "warnings": warnings,
    }


def report(path: Path) -> dict:
    """Summarize slicer estimates and feature-tagged layers for plate one."""
    return _summary(_read(path))


def _arc(start, end, i, j, ccw):
    """Approximate XY arcs (relative I/J center offsets) with short chords."""
    x, y = start[0] + i, start[1] + j
    r = math.hypot(i, j)
    if not r:
        raise ValueError("Expected an XY arc with I/J center offsets")
    origin = math.atan2(-j, -i)
    final = math.atan2(end[1] - y, end[0] - x)
    sign = 1 if ccw else -1
    sweep = sign * ((sign * (final - origin)) % math.tau or math.tau)
    n = max(2, min(720, math.ceil(abs(sweep) * max(10, math.sqrt(r / 0.05)))))
    angles = (origin + sweep * k / n for k in range(1, n))
    return [start, *[(x + r * math.cos(a), y + r * math.sin(a)) for a in angles], end]


_WORD = re.compile(rb"([XYEIJ])(-?(?:\d+(?:\.\d*)?|\.\d+))")


def _number(value):
    v = float(value)
    if not math.isfinite(v) or abs(v) > 1e8:
        raise ValueError("Invalid G-code coordinate")
    return v


def _paths(data, target):
    # Bambu Studio uses absolute XY and relative E by default.
    relative_xy, relative_e = False, True
    x = y = e = 0.0
    layer = points = 0
    z = None
    width = 0.42
    group = None
    skip = False
    segments = []
    for line in BytesIO(data):
        if len(line) > 1_000_000:
            raise ValueError("G-code line exceeds size limit")
        if line.startswith(b"; Z_HEIGHT:"):
            layer += 1
            if layer > target:
                break
            z = _number(line.split(b":", 1)[1])
            group = None
        elif line.startswith(b"; FEATURE: "):
            group = _GROUP.get(line[11:80].strip().decode("ascii", "ignore"))
        elif line.startswith(b"; LINE_WIDTH: "):
            width = _number(line.split(b":", 1)[1])
            if not 0 < width < 10:
                raise ValueError("Invalid extrusion width")
        elif line.startswith((b"; WIPE_START", b"; SKIPPABLE_START", b"; FLUSH_START")):
            skip = True
        elif line.startswith((b"; WIPE_END", b"; SKIPPABLE_END", b"; FLUSH_END")):
            skip = False
        elif line.startswith((b"G", b"M")):
            cmd = line.partition(b";")[0].strip()
            op = cmd.split(None, 1)[0]
            if op in (b"G90", b"G91"):
                relative_xy = op == b"G91"
            elif op in (b"M82", b"M83"):
                relative_e = op == b"M83"
            elif op in (b"G0", b"G1", b"G2", b"G3", b"G92"):
                p = {k: _number(v) for k, v in _WORD.findall(cmd)}
                if op == b"G92":
                    x, y, e = p.get(b"X", x), p.get(b"Y", y), p.get(b"E", e)
                    continue
                start = x, y
                x = p.get(b"X", 0) + x if relative_xy else p.get(b"X", x)
                y = p.get(b"Y", 0) + y if relative_xy else p.get(b"Y", y)
                old_e = e
                e = p.get(b"E", 0) + e if relative_e else p.get(b"E", e)
                if layer != target or not group or skip or e <= old_e:
                    continue
                if op in (b"G2", b"G3"):
                    coords = _arc(
                        start, (x, y), p.get(b"I", 0), p.get(b"J", 0), op == b"G3"
                    )
                elif start != (x, y):
                    coords = [start, (x, y)]
                else:
                    continue
                points += len(coords)
                if points > 400_000:
                    raise ValueError("Layer too complex to preview")
                segments.append((group, width, coords))
    if not segments:
        raise ValueError("No supported model extrusions on this layer")
    return z, segments


def _render(segments, result):
    # Draw the centerline at a reduced width so adjacent perimeter passes stay distinct.
    width, height = 2400, 1440
    im = Image.new("RGB", (width, height), "#101821")
    draw = ImageDraw.Draw(im)
    try:
        regular = ImageFont.truetype("/System/Library/Fonts/HelveticaNeue.ttc", 39)
        bold = ImageFont.truetype(
            "/System/Library/Fonts/HelveticaNeue.ttc", 58, index=1
        )
    except OSError:
        regular, bold = ImageFont.load_default(size=38), ImageFont.load_default(size=56)
    draw.text(
        (76, 92),
        f"Layer {result['layer']} / {result['layers']}",
        fill="#f3f7fa",
        font=bold,
        anchor="lm",
    )
    draw.text(
        (2324, 92),
        f"Z = {result['z_mm']:.2f} mm",
        fill="#c6d1de",
        font=regular,
        anchor="rm",
    )

    left, bottom, right, top = result["bounds_mm"]
    scale = min(2220 / (right - left), 1050 / (top - bottom))
    cx, cy = (left + right) / 2, (top + bottom) / 2
    for i in range(-27, 28):
        for j in range(-13, 14):
            x, y = 1200 + 40 * i, 720 + 40 * j
            draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill="#314250")
    for group, line_width, points in segments:
        xy = [
            (round(1200 + (x - cx) * scale), round(720 - (y - cy) * scale))
            for x, y in points
        ]
        draw.line(
            xy,
            fill=_PALETTE[group],
            width=max(2, round(line_width * scale * 0.76)),
            joint="curve",
        )

    x = 76
    for group, color in _PALETTE.items():
        if group in result["layer_features"]:
            draw.rounded_rectangle((x, 1338, x + 48, 1354), 8, fill=color)
            draw.text((x + 64, 1346), group, fill="#f3f7fa", font=regular, anchor="lm")
            x += int(draw.textlength(group, font=regular)) + 112
    exponent = 10 ** math.floor(math.log10(300 / scale))
    mm = max(n * exponent for n in (1, 2, 5) if n * exponent * scale <= 300.01)
    draw.text((2324, 1310), f"{mm:g} mm", fill="#c6d1de", font=regular, anchor="rm")
    draw.line(
        [
            (2324 - mm * scale, 1340),
            (2324 - mm * scale, 1360),
            (2324, 1360),
            (2324, 1340),
        ],
        fill="#c6d1de",
        width=4,
    )
    png = BytesIO()
    im.resize((1200, 720), Image.Resampling.LANCZOS).save(png, format="PNG")
    return png.getvalue()


def preview(path: Path, layer: int | None = None) -> tuple[dict, bytes]:
    """Preview tagged model extrusions from above. Layer indices start at one."""
    data = _read(path)
    result = _summary(data)
    if layer is None:
        layer = (result["layers"] + 1) // 2
    if type(layer) is not int or not 1 <= layer <= result["layers"]:
        raise ValueError(f"Choose a layer from 1 to {result['layers']}")
    z, segments = _paths(data, layer)
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    lengths = Counter()
    for feature, width, path_points in segments:
        lengths[feature] += sum(math.dist(a, b) for a, b in pairwise(path_points))
        for x, y in path_points:
            x0, y0 = min(x0, x - width / 2), min(y0, y - width / 2)
            x1, y1 = max(x1, x + width / 2), max(y1, y + width / 2)
    if not 0.001 < min(x1 - x0, y1 - y0) or max(x1 - x0, y1 - y0) > 2000:
        raise ValueError("Invalid layer extents")
    result.update(
        layer=layer,
        z_mm=z,
        layer_features=sorted(lengths),
        path_mm={k: round(v, 3) for k, v in lengths.items()},
        bounds_mm=[round(v, 4) for v in (x0, y0, x1, y1)],
    )
    return result, _render(segments, result)
