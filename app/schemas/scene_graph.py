from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class Point2D(BaseModel):
    x: float
    y: float


class WallSegment(BaseModel):
    id: str
    start: Point2D
    end: Point2D
    thickness: float = 0.18
    height: float = 2.85
    is_exterior: bool = False
    material: str = "plaster_warm"


class DoorOpening(BaseModel):
    id: str
    wall_id: str
    center: Point2D
    width: float = 0.92
    height: float = 2.12
    swing_deg: float = 90.0
    style: str = "wood_door"


class WindowOpening(BaseModel):
    id: str
    wall_id: str
    center: Point2D
    width: float = 1.40
    height: float = 1.35
    sill_height: float = 0.85


class RoomNode(BaseModel):
    id: str
    name: str
    room_type: str = "living_room"
    polygon: list[Point2D]
    center: Point2D
    area_sqm: float
    floor_material: str = "oak_hardwood"
    ceiling_height: float = 2.85
    color_hint: str = "#e8dcc4"


class FurnitureItem(BaseModel):
    id: str
    name: str
    category: str
    room_id: str
    position: list[float] = Field(description="[x, y, z] in meters (Y-up)")
    size: list[float] = Field(description="[width, height, depth] in meters")
    rotation_y_deg: float = 0.0
    material: str = "fabric_linen"
    asset_source: Literal["procedural", "tripo", "meshy"] = "procedural"
    external_glb_url: str | None = None


class LightNode(BaseModel):
    id: str
    room_id: str
    light_type: Literal["ambient", "point", "directional"] = "point"
    position: list[float]
    color: str = "#fff5e4"
    intensity: float = 1.2


class SceneGraph(BaseModel):
    scene_id: str
    title: str
    source_type: Literal[
        "floorplan_image",
        "floorplan_pdf",
        "floorplan_dxf",
        "text_prompt",
        "preset",
    ] = "text_prompt"
    style_preset: str = "modern_warm"
    units: str = "meters"
    bounds_meters: list[float] = Field(default_factory=lambda: [12.0, 11.0])
    rooms: list[RoomNode] = Field(default_factory=list)
    walls: list[WallSegment] = Field(default_factory=list)
    doors: list[DoorOpening] = Field(default_factory=list)
    windows: list[WindowOpening] = Field(default_factory=list)
    furniture: list[FurnitureItem] = Field(default_factory=list)
    lights: list[LightNode] = Field(default_factory=list)
    annotations: list[dict[str, Any]] = Field(default_factory=list)
    placement_rules: list[str] = Field(default_factory=list)
    parser_backend: str = "local_cv"
    notes: list[str] = Field(default_factory=list)


class PBRMaterialSpec(BaseModel):
    name: str
    category: str
    albedo_url: str
    normal_url: str
    roughness_url: str
    ao_url: str
    repeat: list[float] = Field(default_factory=lambda: [2.0, 2.0])
    roughness_factor: float = 0.65
    metallic_factor: float = 0.05
    source: str = "local_procedural"


class GaussianSplatSummary(BaseModel):
    splat_count: int
    ply_url: str
    depth_regularized: bool = True
    geometry_valid: bool = True
    validation_notes: list[str] = Field(default_factory=list)


class StageTimings(BaseModel):
    parsing_ms: float
    scene_graph_ms: float
    geometry_ms: float
    pbr_ms: float
    export_ms: float
    total_ms: float
    manual_cad_baseline_minutes: float = 240.0
    speedup_factor: float = 1.0


class EvaluationMetrics(BaseModel):
    geometric_accuracy_score: float = Field(ge=0.0, le=100.0)
    wall_orthogonality_pct: float
    room_coverage_pct: float
    collision_free_pct: float
    rendering_fidelity_score: float = Field(ge=0.0, le=100.0)
    pbr_channel_coverage_pct: float
    splat_density_pts_per_sqm: float
    walkthrough_usability_score: float = Field(ge=0.0, le=100.0)
    triangle_count: int
    vertex_count: int
    estimated_draw_calls: int
    webxr_ready: bool
    navigable_floor_pct: float
    timings: StageTimings


class ProviderStatus(BaseModel):
    id: str
    name: str
    role: str
    configured: bool
    mode: Literal["api", "local_fallback"]
    model: str | None = None
    notes: str = ""


class SynthesisResult(BaseModel):
    job_id: str
    scene_graph: SceneGraph
    materials: dict[str, PBRMaterialSpec]
    gaussian_splat: GaussianSplatSummary
    exports: dict[str, str]
    metrics: EvaluationMetrics
    providers_used: dict[str, Any]
    floorplan_preview_url: str | None = None
