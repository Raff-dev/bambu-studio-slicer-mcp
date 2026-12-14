"""Bounded public MCP parameters. Distances are in mm and speeds are in mm/s."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .profiles import MACHINE

Angle = Annotated[float, Field(ge=-360, le=360)]
Speed = Annotated[int, Field(ge=1, le=1000)]
Count = Annotated[int, Field(ge=1, le=256)]
Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Transform(Parameters):
    scale: float = Field(1, ge=0.01, le=100)
    rotate_x: Angle = 0
    rotate_y: Angle = 0
    rotate_z: Angle = 0
    copies: Count = 1


class Part(Transform):
    model: str
    slot: int = Field(1, ge=1, le=4, description="One-based project filament index")


class PlateSettings(Parameters):
    machine: str = MACHINE
    process: str | None = None
    filament: str | None = None
    plate: Literal["Textured PEI Plate", "High Temp Plate"] = "Textured PEI Plate"
    walls: int | None = Field(None, ge=1, le=12)
    infill_percent: int | None = Field(None, ge=0, le=100)
    pattern: Literal["grid", "gyroid", "rectilinear", "cubic"] | None = None
    supports: bool | None = None
    brim_mm: int | None = Field(None, ge=0, le=15)
    gap_mm: float = Field(3, ge=0.5, le=50)
    margin_mm: float = Field(1, ge=0, le=50)
    auto_orient: bool = Field(
        False,
        description="Try six base orientations. Placement may turn parts 90° in XY.",
    )
    layer_height_mm: float | None = Field(None, gt=0, le=1)
    nozzle_c: int | None = Field(None, ge=150, le=320)
    bed_c: int | None = Field(None, ge=20, le=80)
    first_layer_nozzle_c: int | None = Field(None, ge=150, le=320)
    first_layer_bed_c: int | None = Field(None, ge=20, le=80)
    outer_wall_speed: Speed | None = None
    inner_wall_speed: Speed | None = None
    sparse_infill_speed: Speed | None = None
    initial_layer_speed: Speed | None = None
    top_surface_speed: Speed | None = None
    travel_speed: Speed | None = None


class Settings(PlateSettings, Transform):
    """One model with optional copies and plate-wide overrides."""
