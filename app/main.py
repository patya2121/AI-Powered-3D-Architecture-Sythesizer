from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import get_settings
from app.pipeline.architectural_symbols import (
    ARCHITECTURAL_DEFAULTS,
    APPLIANCE_ABBREVIATIONS,
    SYMBOL_LEGEND,
)
from app.pipeline.orchestrator import SynthesisOrchestrator
from app.schemas.scene_graph import FurnitureItem, Point2D, SceneGraph


settings = get_settings()
orchestrator = SynthesisOrchestrator(settings)

app = FastAPI(
    title="AI-Powered 3D Architectural Synthesizer",
    description="Bridging 2D floor plans and text prompts with real-time 3D spatial computing & WebXR.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Ensure output and sample dirs exist before mounting
settings.outputs_path.mkdir(parents=True, exist_ok=True)
settings.samples_path.mkdir(parents=True, exist_ok=True)

app.mount("/outputs", StaticFiles(directory=str(settings.outputs_path)), name="outputs")
app.mount("/samples", StaticFiles(directory=str(settings.samples_path)), name="samples")
if settings.web_path.exists():
    app.mount("/static", StaticFiles(directory=str(settings.web_path)), name="static")


class AddRoomRequest(BaseModel):
    name: str = "Home Office"
    room_type: str = "study"
    width_m: float = 3.6
    depth_m: float = 3.4


class UpdateFurnitureRequest(BaseModel):
    furniture: list[FurnitureItem]


class UpdateRoomRequest(BaseModel):
    polygon: Optional[list[Point2D]] = None
    name: Optional[str] = None
    room_type: Optional[str] = None


class SplitRoomRequest(BaseModel):
    axis: str


class MergeRoomsRequest(BaseModel):
    room_id_a: str
    room_id_b: str


class UpdateSceneGraphRequest(BaseModel):
    scene_graph: SceneGraph


@app.get("/")
def serve_index() -> FileResponse:
    index_file = settings.web_path / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend web/index.html not found")
    return FileResponse(index_file)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ai-3d-architectural-synthesizer"}


@app.get("/api/providers")
def get_providers() -> list[dict]:
    return [s.model_dump() for s in orchestrator.registry.list_statuses()]


@app.get("/api/symbols")
def get_architectural_symbols() -> dict:
    return {
        "legend": SYMBOL_LEGEND,
        "abbreviations": APPLIANCE_ABBREVIATIONS,
        "defaults": ARCHITECTURAL_DEFAULTS,
    }


@app.get("/api/presets")
def get_presets() -> list[dict]:
    sample_exists = (settings.samples_path / "sample_3bhk_apartment.jpg").exists()
    return [
        {
            "id": "sample_3bhk",
            "title": "3-Bedroom Modern Apartment (Uploaded Sample)",
            "description": "Calibrated 3BHK layout matching the uploaded blueprint: Balcony, Living, Dining, Kitchen Island, Primary Suite, 2 Bedrooms, 2 Baths.",
            "preview_url": "/samples/sample_3bhk_apartment.jpg" if sample_exists else None,
            "prompt": "3-bedroom modern apartment floor plan with balcony, kitchen island, dining area, and 2 baths",
        },
        {
            "id": "studio_loft",
            "title": "Minimalist Studio Loft",
            "description": "Open-plan urban studio with balcony, open kitchen, and full bath.",
            "preview_url": None,
            "prompt": "Minimalist studio loft with balcony and open kitchen",
        },
        {
            "id": "2bhk_villa",
            "title": "2-Bedroom Apartment + Study",
            "description": "2-bedroom residence featuring living/dining core, balcony, and study.",
            "preview_url": None,
            "prompt": "2-bedroom modern apartment with study and balcony",
        },
    ]


@app.post("/api/synthesize")
async def synthesize_scene(
    prompt: Optional[str] = Form(default=None),
    preset_id: Optional[str] = Form(default=None),
    style_preset: str = Form(default="modern_warm"),
    provider: str = Form(default="auto"),
    use_external_assets: bool = Form(default=False),
    use_remote_textures: bool = Form(default=False),
    use_xatlas: bool = Form(default=False),
    known_width_m: Optional[float] = Form(default=None, ge=1, le=100),
    known_depth_m: Optional[float] = Form(default=None, ge=1, le=100),
    file: Optional[UploadFile] = File(default=None),
) -> JSONResponse:
    file_bytes: bytes | None = None
    filename: str | None = None
    if file is not None and file.filename:
        file_bytes = await file.read()
        filename = file.filename

    if not file_bytes and not prompt and not preset_id:
        raise HTTPException(
            status_code=400,
            detail="Provide a floor plan file (PNG/JPG/PDF/DXF), a text prompt, or a preset_id.",
        )

    result = orchestrator.run_synthesis(
        prompt=prompt,
        file_bytes=file_bytes,
        filename=filename,
        preset_id=preset_id,
        style_preset=style_preset,
        provider=provider,
        use_external_assets=use_external_assets,
        use_remote_textures=use_remote_textures,
        use_xatlas=use_xatlas,
        known_width_m=known_width_m,
        known_depth_m=known_depth_m,
    )
    return JSONResponse(content=result.model_dump())


@app.post("/api/jobs/{job_id}/add-room")
def add_room_to_scene(job_id: str, req: AddRoomRequest) -> JSONResponse:
    try:
        result = orchestrator.add_room(
            job_id=job_id,
            name=req.name,
            room_type=req.room_type,
            width_m=req.width_m,
            depth_m=req.depth_m,
        )
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")


@app.delete("/api/jobs/{job_id}/rooms/{room_id}")
def remove_added_room(job_id: str, room_id: str) -> JSONResponse:
    try:
        result = orchestrator.remove_room(job_id=job_id, room_id=room_id)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Added room {room_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/jobs/{job_id}/rooms/{room_id}")
def resize_room(job_id: str, room_id: str, req: UpdateRoomRequest) -> JSONResponse:
    try:
        result = orchestrator.update_room_polygon(
            job_id=job_id, room_id=room_id, polygon=req.polygon, name=req.name, room_type=req.room_type
        )
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Room {room_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/jobs/{job_id}/rooms/{room_id}/split")
def split_scene_room(job_id: str, room_id: str, req: SplitRoomRequest) -> JSONResponse:
    try:
        result = orchestrator.split_room(job_id=job_id, room_id=room_id, axis=req.axis)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Room {room_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/jobs/{job_id}/merge-rooms")
def merge_scene_rooms(job_id: str, req: MergeRoomsRequest) -> JSONResponse:
    try:
        result = orchestrator.merge_rooms(job_id=job_id, room_id_a=req.room_id_a, room_id_b=req.room_id_b)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/jobs/{job_id}/scene-graph")
def update_scene_graph(job_id: str, req: UpdateSceneGraphRequest) -> JSONResponse:
    try:
        result = orchestrator.update_scene_graph(job_id=job_id, scene_graph=req.scene_graph)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.post("/api/jobs/{job_id}/furniture")
def update_scene_furniture(job_id: str, req: UpdateFurnitureRequest) -> JSONResponse:
    try:
        result = orchestrator.update_furniture(job_id=job_id, furniture=req.furniture)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> JSONResponse:
    try:
        result = orchestrator.get_job(job_id)
        return JSONResponse(content=result.model_dump())
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")


@app.get("/api/jobs/{job_id}/export/{fmt}")
def download_export(job_id: str, fmt: str) -> FileResponse:
    mapping = {
        "glb": "scene.glb",
        "gltf": "scene.gltf",
        "obj": "scene.obj",
        "ply": "scene_mesh.ply",
        "splats": "scene_splats.ply",
        "json": "scene_graph.json",
    }
    if fmt not in mapping:
        raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")
    target = settings.outputs_path / job_id / "exports" / mapping[fmt]
    if not target.exists():
        raise HTTPException(status_code=404, detail="Export file not found")
    return FileResponse(path=target, filename=f"{job_id}_{mapping[fmt]}")
