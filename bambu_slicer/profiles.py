"""Resolve Bambu's bundled system presets without reading any user profiles."""

import json
from copy import deepcopy
from functools import lru_cache

MACHINE = "Bambu Lab A1 mini 0.4 nozzle"
SPEEDS = (
    "outer_wall_speed",
    "inner_wall_speed",
    "sparse_infill_speed",
    "initial_layer_speed",
    "top_surface_speed",
    "travel_speed",
)


def bed(machine):
    points = [tuple(map(float, p.split("x"))) for p in machine["printable_area"]]
    return (
        max(p[0] for p in points),
        max(p[1] for p in points),
        float(machine["printable_height"]),
    )


class Catalog:
    def __init__(self, app):
        base = app / "Resources/profiles/BBL"
        if not base.is_dir():
            raise ValueError("Bambu Studio BBL profiles not found")
        self.raw = {}
        self.cache = {}
        self.choices = {}
        for kind in ("machine", "process", "filament"):
            for path in sorted((base / kind).glob("*.json")):
                data = json.loads(path.read_bytes())
                if isinstance(data, dict) and data.get("name"):
                    self.raw[kind, data["name"]] = data
        for (kind, name), data in self.raw.items():
            if kind == "machine" and data.get("instantiation") == "true":
                self.choices[name] = {"process": [], "filament": []}
        for (kind, name), data in self.raw.items():
            if kind == "machine" or data.get("instantiation") != "true":
                continue
            try:
                profile = self._resolve(kind, name)
            except ValueError:
                continue
            for printer in profile.get("compatible_printers", []):
                if printer in self.choices:
                    self.choices[printer][kind].append(name)

    def _resolve(self, kind, name, depth=0):
        key = kind, name
        if key in self.cache:
            return self.cache[key]
        if depth > 20 or key not in self.raw:
            raise ValueError(f"Unknown {kind} preset or invalid inheritance")
        entry = self.raw[key].copy()
        parent = entry.pop("inherits", None)
        base = self._resolve(kind, parent, depth + 1).copy() if parent else {}
        for template in entry.pop("include", []):
            base.update(self._resolve(kind, template, depth + 1))
        self.cache[key] = {**base, **entry}
        return self.cache[key]

    def get(self, kind, name):
        return deepcopy(self._resolve(kind, name))

    def options(self, name):
        if name not in self.choices:
            raise ValueError("Choose a printer and nozzle from list_machines")
        machine = self._resolve("machine", name)
        choices = self.choices[name]
        process = machine.get("default_print_profile")
        filament = (machine.get("default_filament_profile") or [None])[0]
        if process not in choices["process"]:
            process = next((p for p in choices["process"] if "Standard" in p), None)
        if filament not in choices["filament"]:
            filament = next(
                (
                    p
                    for p in choices["filament"]
                    if p.startswith(
                        ("Bambu PLA Basic @", "Generic PLA @", "Bambu PLA Lite @")
                    )
                ),
                None,
            )
        return {
            "machine": name,
            "build_mm": bed(machine),
            "layer_range_mm": [
                float(machine[key][0])
                for key in ("min_layer_height", "max_layer_height")
            ],
            "default_process": process,
            "default_filament": filament,
            **deepcopy(choices),
        }


@lru_cache(maxsize=1)
def catalog(app):
    return Catalog(app)


def _set(entry, key, value):
    old = entry.get(key)
    entry[key] = [str(value)] * len(old) if isinstance(old, list) else str(value)


def configure(app, s):
    db = catalog(app)
    options = db.options(s.machine)
    process = s.process or options["default_process"]
    filament = s.filament or options["default_filament"]
    if process not in options["process"] or filament not in options["filament"]:
        raise ValueError(
            "Choose compatible process and filament presets from list_profiles"
        )
    m = db.get("machine", s.machine)
    p = db.get("process", process)
    f = db.get("filament", filament)
    m["curr_bed_type"] = s.plate
    if s.walls is not None:
        p["wall_loops"] = str(s.walls)
    if s.infill_percent is not None:
        p["sparse_infill_density"] = f"{s.infill_percent}%"
    if s.pattern:
        p["sparse_infill_pattern"] = s.pattern
    if s.supports is not None:
        p["enable_support"] = str(int(s.supports))
    if s.brim_mm is not None:
        p["brim_type"] = "outer_only" if s.brim_mm else "no_brim"
        p["brim_width"] = str(s.brim_mm)
    if s.layer_height_mm is not None:
        low, high = options["layer_range_mm"]
        if not low <= s.layer_height_mm <= high:
            raise ValueError(f"Layer height must be {low}–{high} mm for this nozzle")
        p["layer_height"] = str(s.layer_height_mm)
    for key in SPEEDS:
        value = getattr(s, key)
        if value is not None:
            limit = min(
                float(m[k][0]) for k in ("machine_max_speed_x", "machine_max_speed_y")
            )
            if value > limit:
                raise ValueError(f"Speed override exceeds {limit:g} mm/s")
            _set(p, key, value)

    bed_key = (
        "textured_plate_temp" if s.plate == "Textured PEI Plate" else "hot_plate_temp"
    )
    for initial in (False, True):
        suffix = "_initial_layer" if initial else ""
        nozzle = s.first_layer_nozzle_c if initial else s.nozzle_c
        temp = s.first_layer_bed_c if initial else s.bed_c
        if nozzle is not None:
            low, high = [
                float(f["nozzle_temperature_range_" + k][0]) for k in ("low", "high")
            ]
            if not low <= nozzle <= high:
                raise ValueError(
                    f"Nozzle temperature outside filament range {low:g}–{high:g} °C"
                )
            _set(f, "nozzle_temperature" + suffix, nozzle)
        if temp is not None:
            key = bed_key + suffix
            if float(f.get(key, ["0"])[0]) <= 0:
                raise ValueError("Plate temperature unavailable for this filament")
            _set(f, key, temp)
    return {"machine": m, "process": p, "filament": f}
