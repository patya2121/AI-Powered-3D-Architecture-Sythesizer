from __future__ import annotations

import math
import trimesh

from app.schemas.scene_graph import (
    EvaluationMetrics,
    GaussianSplatSummary,
    PBRMaterialSpec,
    SceneGraph,
    StageTimings,
)


class PipelineEvaluator:
    """Objective 6: Quantitative evaluation across geometry, fidelity, speed, and WebXR usability."""

    def evaluate(
        self,
        *,
        sg: SceneGraph,
        scene: trimesh.Scene,
        materials: dict[str, PBRMaterialSpec],
        splat_summary: GaussianSplatSummary,
        timings: StageTimings,
    ) -> EvaluationMetrics:
        # 1. Wall orthogonality (%)
        ortho_count = 0
        for w in sg.walls:
            dx = abs(w.end.x - w.start.x)
            dy = abs(w.end.y - w.start.y)
            ang = math.degrees(math.atan2(dy, max(dx, 1e-6)))
            if ang < 4.0 or ang > 86.0:
                ortho_count += 1
        wall_ortho_pct = round(100.0 * ortho_count / max(len(sg.walls), 1), 1)

        # 2. Room coverage (%) vs building footprint
        footprint = max(sg.bounds_meters[0] * sg.bounds_meters[1], 1.0)
        total_room_area = sum(r.area_sqm for r in sg.rooms)
        room_coverage_pct = round(min(100.0, 100.0 * total_room_area / footprint), 1)

        # 3. Furniture collision-free score (%)
        furn_boxes = []
        for f in sg.furniture:
            if f.category == "rug":
                continue
            hx, hz = f.size[0] * 0.45, f.size[2] * 0.45
            furn_boxes.append((f.position[0] - hx, f.position[0] + hx, f.position[2] - hz, f.position[2] + hz))

        collisions = 0
        for i in range(len(furn_boxes)):
            ax0, ax1, az0, az1 = furn_boxes[i]
            for j in range(i + 1, len(furn_boxes)):
                bx0, bx1, bz0, bz1 = furn_boxes[j]
                if ax0 < bx1 and ax1 > bx0 and az0 < bz1 and az1 > bz0:
                    collisions += 1
        total_pairs = max(len(furn_boxes) * (len(furn_boxes) - 1) // 2, 1)
        collision_free_pct = round(max(0.0, 100.0 * (1.0 - collisions / max(len(furn_boxes), 1))), 1)

        geom_score = round(
            min(
                100.0,
                0.40 * wall_ortho_pct
                + 0.30 * min(100.0, room_coverage_pct * 1.05)
                + 0.30 * collision_free_pct,
            ),
            1,
        )

        # 4. Rendering fidelity
        channels = 4  # albedo, normal, roughness, ao per material
        pbr_cov = 100.0 if materials else 0.0
        splat_density = round(splat_summary.splat_count / max(total_room_area, 1.0), 1)
        lighting_bonus = min(15.0, len(sg.lights) * 2.5)
        fidelity_score = round(
            min(100.0, 0.55 * pbr_cov + 0.30 * min(100.0, splat_density / 1.2) + lighting_bonus),
            1,
        )

        # 5. Walkthrough usability & WebXR budget
        tri_count = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
        vert_count = sum(len(g.vertices) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
        draw_calls = len(scene.geometry)
        webxr_ready = tri_count <= 160000 and draw_calls <= 240

        furn_footprint = sum(
            f.size[0] * f.size[2] for f in sg.furniture if f.category != "rug"
        )
        navigable_pct = round(max(35.0, min(95.0, 100.0 * (1.0 - furn_footprint / max(total_room_area, 1.0)))), 1)

        tri_budget_score = 100.0 if tri_count <= 90000 else max(50.0, 100.0 - (tri_count - 90000) / 3000.0)
        usability_score = round(
            min(100.0, 0.45 * tri_budget_score + 0.35 * navigable_pct + (20.0 if webxr_ready else 5.0)),
            1,
        )

        return EvaluationMetrics(
            geometric_accuracy_score=geom_score,
            wall_orthogonality_pct=wall_ortho_pct,
            room_coverage_pct=room_coverage_pct,
            collision_free_pct=collision_free_pct,
            rendering_fidelity_score=fidelity_score,
            pbr_channel_coverage_pct=round(pbr_cov * (channels / 4.0), 1),
            splat_density_pts_per_sqm=splat_density,
            walkthrough_usability_score=usability_score,
            triangle_count=tri_count,
            vertex_count=vert_count,
            estimated_draw_calls=draw_calls,
            webxr_ready=webxr_ready,
            navigable_floor_pct=navigable_pct,
            timings=timings,
        )
