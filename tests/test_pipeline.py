from __future__ import annotations

import io
from pathlib import Path

import ezdxf
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_and_providers():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    p = client.get("/api/providers")
    assert p.status_code == 200
    ids = {item["id"] for item in p.json()}
    assert {"local_cv", "gemini", "openai", "huggingface", "tripo", "meshy"} <= ids


def test_preset_3bhk_end_to_end():
    resp = client.post(
        "/api/synthesize",
        data={"preset_id": "sample_3bhk", "style_preset": "modern_warm", "provider": "local"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    sg = data["scene_graph"]
    assert len(sg["rooms"]) == 10
    assert len(sg["walls"]) >= 12
    assert len(sg["furniture"]) >= 18
    assert data["gaussian_splat"]["splat_count"] > 1000
    assert data["metrics"]["geometric_accuracy_score"] > 70.0
    assert data["metrics"]["webxr_ready"] is True

    job_id = data["job_id"]
    for fmt in ("glb", "gltf", "obj", "ply", "splats", "json"):
        dl = client.get(f"/api/jobs/{job_id}/export/{fmt}")
        assert dl.status_code == 200
        assert len(dl.content) > 100

    # Iterative loop: add a new room
    add_resp = client.post(
        f"/api/jobs/{job_id}/add-room",
        json={"name": "Sunroom", "room_type": "study", "width_m": 3.5, "depth_m": 3.2},
    )
    assert add_resp.status_code == 200
    added = add_resp.json()
    assert len(added["scene_graph"]["rooms"]) == 11

    # 2D editor: add custom floor/tile zone (no auto-walls), glass wall, and glass_partition + staircase
    sg_edit = added["scene_graph"]
    wall_count_before = len(sg_edit["walls"])
    sg_edit["rooms"].append({
        "id": "room_floor_tile_1",
        "name": "Patio Tiles",
        "room_type": "floor_zone",
        "polygon": [{"x": 0.0, "y": 12.8}, {"x": 4.0, "y": 12.8}, {"x": 4.0, "y": 15.0}, {"x": 0.0, "y": 15.0}],
        "center": {"x": 2.0, "y": 13.9},
        "area_sqm": 8.8,
        "floor_material": "ceramic_tile",
        "ceiling_height": 2.85,
        "color_hint": "#cfe2ec",
    })
    sg_edit["walls"].append({
        "id": "wall_glass_1",
        "start": {"x": 4.5, "y": 12.8},
        "end": {"x": 7.5, "y": 12.8},
        "thickness": 0.08,
        "height": 2.4,
        "is_exterior": False,
        "material": "glass_railing",
    })
    sg_edit["furniture"].append({
        "id": "furn_glass_part_1",
        "name": "Glass Partition",
        "category": "glass_partition",
        "room_id": "room_living",
        "position": [2.2, 0.0, 4.0],
        "size": [1.8, 2.4, 0.08],
        "rotation_y_deg": 0.0,
        "material": "glass_railing",
        "asset_source": "procedural",
    })
    put_resp = client.put(f"/api/jobs/{job_id}/scene-graph", json={"scene_graph": sg_edit})
    assert put_resp.status_code == 200, put_resp.text
    edited = put_resp.json()["scene_graph"]
    assert len(edited["walls"]) == wall_count_before + 1
    assert any(r["room_type"] == "floor_zone" and r["floor_material"] == "ceramic_tile" for r in edited["rooms"])
    assert any(w["material"] == "glass_railing" for w in edited["walls"])


def test_symbols_and_abbreviations():
    r = client.get("/api/symbols")
    assert r.status_code == 200
    body = r.json()
    assert len(body["legend"]) >= 8
    assert body["abbreviations"]["REF"] == "Refrigerator"
    assert body["defaults"]["ceiling_height_m"] == 2.85


def test_huggingface_adapter_routing_and_fallback():
    from app.adapters.base import AdapterRegistry
    from app.config import Settings

    reg = AdapterRegistry(Settings(hf_token="hf_dummy_token", gemini_api_key="", openai_api_key=""))
    hf_list = reg.get_scene_adapters("huggingface")
    assert len(hf_list) == 1
    assert hf_list[0].provider_id == "huggingface"

    # Even if provider="huggingface" is requested and remote fails (e.g. offline/quota),
    # synthesis must fall back cleanly to the local spatial solver.
    resp = client.post(
        "/api/synthesize",
        data={"prompt": "2-bedroom modern apartment with balcony", "provider": "huggingface"},
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["scene_graph"]["rooms"]) >= 3


def test_all_google_floorplan_samples():
    sample_files = [
        "sample_3bhk_apartment.jpg",
        "google_plan_1_bungalow.webp",
        "google_plan_2_blueprint.jpg",
        "google_plan_3_terrace_spiral.webp",
        "google_plan_4_cad_metric.jpg",
    ]
    for fname in sample_files:
        path = Path("samples") / fname
        assert path.exists(), f"Missing sample: {path}"
        with path.open("rb") as f:
            resp = client.post(
                "/api/synthesize",
                data={"style_preset": "modern_warm", "provider": "local"},
                files={"file": (fname, f, "image/png")},
            )
        assert resp.status_code == 200, f"{fname} failed: {resp.text}"
        data = resp.json()
        sg = data["scene_graph"]
        assert sg["source_type"] == "floorplan_image"
        assert len(sg["rooms"]) >= 3, f"{fname} yielded only {len(sg['rooms'])} rooms"
        assert len(sg["walls"]) >= 4, f"{fname} yielded only {len(sg['walls'])} walls"
        assert len(sg["furniture"]) >= 4, f"{fname} yielded only {len(sg['furniture'])} furniture"
        assert data["gaussian_splat"]["splat_count"] > 500
        assert data["metrics"]["webxr_ready"] is True


def test_text_prompt_and_dxf_synthesis():
    resp = client.post(
        "/api/synthesize",
        data={
            "prompt": "Minimalist studio loft with balcony and open kitchen",
            "style_preset": "minimalist_concrete",
            "provider": "local",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["scene_graph"]["rooms"]) >= 3

    # Build a synthetic DXF floor plan in memory
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (8, 0), (8, 6), (0, 6)], close=True)
    msp.add_line((4, 0), (4, 6))
    msp.add_text("Living Room", dxfattribs={"insert": (2, 3)})
    msp.add_text("Bedroom", dxfattribs={"insert": (6, 3)})
    buf = io.StringIO()
    doc.write(buf)

    dxf_resp = client.post(
        "/api/synthesize",
        data={"style_preset": "luxury_marble", "provider": "local"},
        files={"file": ("plan.dxf", buf.getvalue().encode("utf-8"), "application/dxf")},
    )
    assert dxf_resp.status_code == 200
    assert dxf_resp.json()["scene_graph"]["source_type"] == "floorplan_dxf"
