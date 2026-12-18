from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from app.adapters.base import AdapterRegistry
from app.config import Settings
from app.pipeline.evaluator import PipelineEvaluator
from app.pipeline.geometry_engine import GeometryEngine
from app.pipeline.layout_parser import LayoutParser, ROOM_COLORS, ROOM_FLOOR_MATERIALS, _rect_poly
from app.pipeline.material_synthesis import MaterialSynthesizer
from app.pipeline.mesh_exporter import MeshExporter
from app.schemas.scene_graph import (
    DoorOpening,
    FurnitureItem,
    LightNode,
    Point2D,
    RoomNode,
    SceneGraph,
    StageTimings,
    SynthesisResult,
    WallSegment,
    WindowOpening,
)


class SynthesisOrchestrator:
    """End-to-end pipeline coordinator implementing Modules 1 -> 4 + Evaluation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.registry = AdapterRegistry(settings)
        self.parser = LayoutParser(self.registry)
        self.geometry = GeometryEngine(self.registry)
        self.materials = MaterialSynthesizer(self.registry)
        self.exporter = MeshExporter()
        self.evaluator = PipelineEvaluator()

    def run_synthesis(
        self,
        *,
        prompt: str | None = None,
        file_bytes: bytes | None = None,
        filename: str | None = None,
        preset_id: str | None = None,
        style_preset: str = "modern_warm",
        provider: str = "auto",
        use_external_assets: bool = False,
        use_remote_textures: bool = False,
        use_xatlas: bool = False,
        known_width_m: float | None = None,
        known_depth_m: float | None = None,
    ) -> SynthesisResult:
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        job_dir = self.settings.outputs_path / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        t0 = time.perf_counter()
        preview_img: Image.Image | None = None

        if preset_id == "sample_3bhk":
            sg = self.parser.build_3bhk_apartment_scene(style_preset=style_preset, source_type="preset")
            sg = self.parser._finalize_scene_graph(sg)
            sample_file = self.settings.samples_path / "sample_3bhk_apartment.jpg"
            if sample_file.exists():
                preview_img = Image.open(sample_file).convert("RGB")
        elif preset_id == "studio_loft":
            sg = self.parser._synthesize_from_prompt("Modern studio loft with balcony and open kitchen", style_preset)
            sg = self.parser._finalize_scene_graph(sg)
        elif preset_id == "2bhk_villa":
            sg = self.parser._synthesize_from_prompt("2-bedroom modern apartment with study and balcony", style_preset)
            sg = self.parser._finalize_scene_graph(sg)
        else:
            sg, preview_img = self.parser.parse(
                prompt=prompt,
                file_bytes=file_bytes,
                filename=filename,
                style_preset=style_preset,
                provider=provider,
            )

        self._apply_known_dimensions(sg, known_width_m=known_width_m, known_depth_m=known_depth_m)
        self.parser.fit_furniture_to_rooms(sg)

        t_parse = time.perf_counter()

        preview_url: str | None = None
        if preview_img is not None:
            preview_path = job_dir / "floorplan_preview.png"
            preview_img.save(preview_path)
            preview_url = f"/outputs/{job_id}/floorplan_preview.png"

        t_sg = time.perf_counter()

        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=sg,
            preview_url=preview_url,
            parsing_ms=(t_parse - t0) * 1000.0,
            scene_graph_ms=(t_sg - t_parse) * 1000.0,
            use_external_assets=use_external_assets,
            use_remote_textures=use_remote_textures,
            use_xatlas=use_xatlas,
        )

    @staticmethod
    def _apply_known_dimensions(
        sg: SceneGraph,
        *,
        known_width_m: float | None,
        known_depth_m: float | None,
    ) -> None:
        supplied = [value for value in (known_width_m, known_depth_m) if value is not None]
        if not supplied:
            return
        if any(not 1.0 <= value <= 100.0 for value in supplied):
            raise ValueError("Known plan dimensions must be between 1 and 100 meters.")
        old_width, old_depth = sg.bounds_meters
        if old_width <= 0 or old_depth <= 0:
            raise ValueError("The extracted plan has invalid dimensions and cannot be calibrated.")
        if known_width_m is not None and known_depth_m is not None:
            scale_x = known_width_m / old_width
            scale_z = known_depth_m / old_depth
        else:
            uniform = supplied[0] / (old_width if known_width_m is not None else old_depth)
            scale_x = scale_z = uniform

        for room in sg.rooms:
            room.polygon = [Point2D(x=point.x * scale_x, y=point.y * scale_z) for point in room.polygon]
            room.center = Point2D(x=room.center.x * scale_x, y=room.center.y * scale_z)
            room.area_sqm = round(room.area_sqm * scale_x * scale_z, 2)
        for wall in sg.walls:
            wall.start = Point2D(x=wall.start.x * scale_x, y=wall.start.y * scale_z)
            wall.end = Point2D(x=wall.end.x * scale_x, y=wall.end.y * scale_z)
            wall.thickness *= (scale_x + scale_z) * 0.5
        for opening in [*sg.doors, *sg.windows]:
            wall = next((item for item in sg.walls if item.id == opening.wall_id), None)
            horizontal = wall is None or abs(wall.end.x - wall.start.x) >= abs(wall.end.y - wall.start.y)
            factor = scale_x if horizontal else scale_z
            opening.center = Point2D(x=opening.center.x * scale_x, y=opening.center.y * scale_z)
            opening.width *= factor
        for item in sg.furniture:
            item.position[0] *= scale_x
            item.position[2] *= scale_z
            item.size[0] *= scale_x
            item.size[2] *= scale_z
        for light in sg.lights:
            light.position[0] *= scale_x
            light.position[2] *= scale_z
        sg.bounds_meters = [known_width_m or old_width * scale_x, known_depth_m or old_depth * scale_z]
        sg.notes.append("Calibrated plan scale from user-provided overall dimensions.")

    def add_room(
        self,
        *,
        job_id: str,
        name: str,
        room_type: str = "study",
        width_m: float = 3.6,
        depth_m: float = 3.4,
    ) -> SynthesisResult:
        """Iterative loop (Slide 12): Add a new room to an existing job and re-synthesize."""
        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")

        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        t0 = time.perf_counter()

        # Attach new room cleanly along the east wall
        x0 = round(sg.bounds_meters[0], 2)
        y0 = 0.0
        x1 = round(x0 + width_m, 2)
        y1 = round(depth_m, 2)

        rid = f"room_ext_{len(sg.rooms) + 1}"
        new_room = RoomNode(
            id=rid,
            name=name or f"Added {room_type.replace('_', ' ').title()}",
            room_type=room_type,
            polygon=_rect_poly(x0, y0, x1, y1),
            center=Point2D(x=round((x0 + x1) * 0.5, 2), y=round((y0 + y1) * 0.5, 2)),
            area_sqm=round(width_m * depth_m, 2),
            floor_material=ROOM_FLOOR_MATERIALS.get(room_type, "oak_hardwood"),
            color_hint=ROOM_COLORS.get(room_type, "#dce2d8"),
        )
        sg.rooms.append(new_room)
        sg.bounds_meters = [x1, max(sg.bounds_meters[1], y1)]

        # Add perimeter walls + shared connecting doorway
        w_n = WallSegment(id=f"w_{rid}_n", start=Point2D(x=x0, y=y0), end=Point2D(x=x1, y=y0), is_exterior=True)
        w_e = WallSegment(id=f"w_{rid}_e", start=Point2D(x=x1, y=y0), end=Point2D(x=x1, y=y1), is_exterior=True)
        w_s = WallSegment(id=f"w_{rid}_s", start=Point2D(x=x0, y=y1), end=Point2D(x=x1, y=y1), is_exterior=True)
        w_conn = WallSegment(id=f"w_{rid}_conn", start=Point2D(x=x0, y=y0), end=Point2D(x=x0, y=y1), is_exterior=False)
        sg.walls.extend([w_n, w_e, w_s, w_conn])

        sg.doors.append(
            DoorOpening(
                id=f"door_{rid}",
                wall_id=w_conn.id,
                center=Point2D(x=x0, y=round((y0 + y1) * 0.5, 2)),
                width=0.92,
            )
        )
        sg.windows.append(
            WindowOpening(
                id=f"win_{rid}",
                wall_id=w_e.id,
                center=Point2D(x=x1, y=round((y0 + y1) * 0.5, 2)),
                width=min(1.6, depth_m * 0.5),
            )
        )
        sg.furniture.extend(self.parser.populate_furniture_for_room(new_room, sg.doors))
        sg.lights.append(
            LightNode(
                id=f"light_{rid}",
                room_id=rid,
                light_type="point",
                position=[new_room.center.x, 2.6, new_room.center.y],
                intensity=1.2,
            )
        )
        sg.notes.append(f"Iterative loop: added '{new_room.name}' ({width_m}m x {depth_m}m).")
        t1 = time.perf_counter()

        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=sg,
            preview_url=prev.floorplan_preview_url,
            parsing_ms=2.0,
            scene_graph_ms=(t1 - t0) * 1000.0,
        )

    def remove_room(self, *, job_id: str, room_id: str) -> SynthesisResult:
        """Remove a room created by the add-room control and rebuild its scene."""
        if not room_id.startswith("room_ext_"):
            raise ValueError("Only rooms added in the Add Room panel can be removed.")

        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")

        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        room = next((item for item in sg.rooms if item.id == room_id), None)
        if room is None:
            raise FileNotFoundError(f"Added room {room_id} not found")

        sg.rooms = [item for item in sg.rooms if item.id != room_id]
        removed_wall_ids = {
            wall.id for wall in sg.walls if wall.id.startswith(f"w_{room_id}_")
        }
        sg.walls = [wall for wall in sg.walls if wall.id not in removed_wall_ids]
        sg.doors = [door for door in sg.doors if door.wall_id not in removed_wall_ids]
        sg.windows = [window for window in sg.windows if window.wall_id not in removed_wall_ids]
        sg.furniture = [item for item in sg.furniture if item.room_id != room_id]
        sg.lights = [light for light in sg.lights if light.room_id != room_id]

        all_points = [point for remaining in sg.rooms for point in remaining.polygon]
        if all_points:
            sg.bounds_meters = [
                round(max(point.x for point in all_points), 2),
                round(max(point.y for point in all_points), 2),
            ]
        sg.notes.append(f"Removed added room '{room.name}'.")
        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=sg,
            preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0,
            scene_graph_ms=2.0,
        )
    def update_furniture(self, *, job_id: str, furniture: list[FurnitureItem]) -> SynthesisResult:
        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")
        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        sg.furniture = furniture
        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=sg,
            preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0,
            scene_graph_ms=2.0,
        )

    def update_room_polygon(
        self,
        *,
        job_id: str,
        room_id: str,
        polygon: list[Point2D] | None = None,
        name: str | None = None,
        room_type: str | None = None,
    ) -> SynthesisResult:
        """Resize a room from its editable floor-plan outline and rebuild the scene."""
        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")

        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        room = next((item for item in sg.rooms if item.id == room_id), None)
        if room is None:
            raise FileNotFoundError(f"Room {room_id} not found")
        room_type_changed = room_type is not None and room_type != room.room_type
        if name is not None:
            room.name = name.strip() or room.name
        if room_type is not None:
            room.room_type = room_type
            room.floor_material = ROOM_FLOOR_MATERIALS.get(room_type, room.floor_material)
            room.color_hint = ROOM_COLORS.get(room_type, room.color_hint)
        if polygon is not None:
            if len(polygon) < 3:
                raise ValueError("A room outline needs at least three corners.")
            if any(not (0 <= point.x <= 100 and 0 <= point.y <= 100) for point in polygon):
                raise ValueError("Room corners must stay within 0–100 meters of the floor-plan origin.")

        if polygon is not None:
            twice_area = sum(
                polygon[i].x * polygon[(i + 1) % len(polygon)].y
                - polygon[(i + 1) % len(polygon)].x * polygon[i].y
                for i in range(len(polygon))
            )
            area = abs(twice_area) * 0.5
            if area < 1.0:
                raise ValueError("Keep the room at least 1 m² in size.")
            if any(
                ((polygon[(i + 1) % len(polygon)].x - polygon[i].x) ** 2
                 + (polygon[(i + 1) % len(polygon)].y - polygon[i].y) ** 2) ** 0.5 < 0.5
                for i in range(len(polygon))
            ):
                raise ValueError("Room edges must be at least 0.5 meters long.")

        def orientation(a: Point2D, b: Point2D, c: Point2D) -> float:
            return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)

        def intersects(a: Point2D, b: Point2D, c: Point2D, d: Point2D) -> bool:
            return orientation(a, b, c) * orientation(a, b, d) < 0 and orientation(c, d, a) * orientation(c, d, b) < 0

        if polygon is not None:
            count = len(polygon)
            for i in range(count):
                for j in range(i + 1, count):
                    if j in {i, (i + 1) % count} or i == (j + 1) % count:
                        continue
                    if intersects(polygon[i], polygon[(i + 1) % count], polygon[j], polygon[(j + 1) % count]):
                        raise ValueError("Room edges cannot cross each other.")
            room.polygon = polygon
            room.area_sqm = round(area, 2)
            room.center = Point2D(
                x=round(sum(point.x for point in polygon) / count, 2),
                y=round(sum(point.y for point in polygon) / count, 2),
            )
        all_points = [point for item in sg.rooms for point in item.polygon]
        new_width = max(6.0, max(point.x for point in all_points))
        new_depth = max(6.0, max(point.y for point in all_points))

        old_walls = sg.walls
        # Preserve custom-drawn walls and glass partitions; only rebuild walls for enclosed rooms if not floor_zone
        if room.room_type not in {"floor_zone", "tile_zone"}:
            custom_walls = [
                w for w in old_walls
                if w.id.startswith("wall_") and not w.id.startswith("wall_room_")
                or w.material == "glass_railing"
            ]
            rebuilt = self.parser._walls_from_rooms(sg.rooms, new_width, new_depth)
            # Keep custom walls that don't overlap rebuilt walls
            sg.walls = rebuilt + [
                cw for cw in custom_walls
                if not any(
                    abs(cw.start.x - rw.start.x) < 0.2 and abs(cw.start.y - rw.start.y) < 0.2
                    and abs(cw.end.x - rw.end.x) < 0.2 and abs(cw.end.y - rw.end.y) < 0.2
                    for rw in rebuilt
                )
            ]

        def project_to_nearest_wall(center: Point2D) -> tuple[str, Point2D]:
            best: tuple[float, WallSegment, float, float] | None = None
            for wall in sg.walls:
                dx = wall.end.x - wall.start.x
                dy = wall.end.y - wall.start.y
                length2 = dx * dx + dy * dy or 1.0
                t = max(0.0, min(1.0, ((center.x - wall.start.x) * dx + (center.y - wall.start.y) * dy) / length2))
                px = wall.start.x + t * dx
                py = wall.start.y + t * dy
                distance2 = (center.x - px) ** 2 + (center.y - py) ** 2
                if best is None or distance2 < best[0]:
                    best = (distance2, wall, px, py)
            assert best is not None
            return best[1].id, Point2D(x=round(best[2], 3), y=round(best[3], 3))

        for opening in [*sg.doors, *sg.windows]:
            old_wall = next((wall for wall in old_walls if wall.id == opening.wall_id), None)
            target = opening.center
            if old_wall:
                # Prefer a new segment parallel and close to its previous wall when possible.
                candidates = []
                old_dx = old_wall.end.x - old_wall.start.x
                old_dy = old_wall.end.y - old_wall.start.y
                old_len = (old_dx * old_dx + old_dy * old_dy) ** 0.5 or 1.0
                for wall in sg.walls:
                    dx = wall.end.x - wall.start.x
                    dy = wall.end.y - wall.start.y
                    length = (dx * dx + dy * dy) ** 0.5 or 1.0
                    parallel = abs((old_dx * dx + old_dy * dy) / (old_len * length))
                    if parallel > 0.95:
                        candidates.append(wall)
                if candidates:
                    original_walls = sg.walls
                    sg.walls = candidates
                    opening.wall_id, opening.center = project_to_nearest_wall(target)
                    sg.walls = original_walls
                    continue
            opening.wall_id, opening.center = project_to_nearest_wall(target)

        if room_type_changed and room.room_type not in {"floor_zone", "tile_zone"}:
            sg.furniture = [item for item in sg.furniture if item.room_id != room_id]
            sg.furniture.extend(self.parser.populate_furniture_for_room(room, sg.doors))
        self.parser.fit_furniture_to_rooms(sg)

        sg.bounds_meters = [round(new_width, 2), round(new_depth, 2)]
        sg.notes.append(f"Resized room '{room.name}' from the floor plan.")
        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=sg,
            preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0,
            scene_graph_ms=2.0,
        )

    def get_job(self, job_id: str) -> SynthesisResult:
        result_file = self.settings.outputs_path / job_id / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")
        return SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))

    def update_scene_graph(self, *, job_id: str, scene_graph: SceneGraph) -> SynthesisResult:
        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")
        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        if scene_graph.rooms:
            scene_graph.bounds_meters = [
                max(6.0, max(point.x for room in scene_graph.rooms for point in room.polygon)),
                max(6.0, max(point.y for room in scene_graph.rooms for point in room.polygon)),
            ]
        else:
            scene_graph.bounds_meters = [6.0, 6.0]
        self.parser.fit_furniture_to_rooms(scene_graph)
        return self._build_and_export_job(
            job_id=job_id,
            job_dir=job_dir,
            sg=scene_graph,
            preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0,
            scene_graph_ms=2.0,
        )

    def split_room(self, *, job_id: str, room_id: str, axis: str) -> SynthesisResult:
        from shapely.geometry import LineString, Polygon
        from shapely.ops import split

        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")
        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        room = next((item for item in sg.rooms if item.id == room_id), None)
        if room is None:
            raise FileNotFoundError(f"Room {room_id} not found")
        if axis not in {"vertical", "horizontal"}:
            raise ValueError("Split direction must be vertical or horizontal.")
        shape = Polygon([(point.x, point.y) for point in room.polygon]).buffer(0)
        min_x, min_y, max_x, max_y = shape.bounds
        if axis == "vertical":
            coordinate = (min_x + max_x) * 0.5
            cutter = LineString([(coordinate, min_y - 1), (coordinate, max_y + 1)])
        else:
            coordinate = (min_y + max_y) * 0.5
            cutter = LineString([(min_x - 1, coordinate), (max_x + 1, coordinate)])
        parts = [part for part in split(shape, cutter).geoms if part.area >= 1.0]
        if len(parts) != 2:
            raise ValueError("This room cannot be split evenly in that direction.")
        parts.sort(key=lambda part: (part.centroid.x, part.centroid.y))
        existing_ids = {item.id for item in sg.rooms}
        second_id = f"{room_id}_split"
        suffix = 2
        while second_id in existing_ids:
            second_id = f"{room_id}_split{suffix}"
            suffix += 1
        split_rooms = []
        for part, suffix_label, part_id in zip(parts, ("A", "B"), (room.id, second_id)):
            node = room.model_copy(deep=True)
            node.id = part_id
            node.name = f"{room.name} {suffix_label}"
            node.polygon = [Point2D(x=x, y=y) for x, y in list(part.exterior.coords)[:-1]]
            node.center = Point2D(x=part.centroid.x, y=part.centroid.y)
            node.area_sqm = round(part.area, 2)
            split_rooms.append(node)
        sg.rooms = [item for item in sg.rooms if item.id != room_id] + split_rooms
        sg.furniture = [item for item in sg.furniture if item.room_id != room_id]
        for node in split_rooms:
            sg.furniture.extend(self.parser.populate_furniture_for_room(node, sg.doors))
        old_lights = [item for item in sg.lights if item.room_id == room_id]
        sg.lights = [item for item in sg.lights if item.room_id != room_id]
        for index, node in enumerate(split_rooms):
            source = old_lights[min(index, len(old_lights) - 1)] if old_lights else None
            sg.lights.append(LightNode(
                id=f"light_{node.id}", room_id=node.id, light_type="point",
                position=[node.center.x, 2.6, node.center.y],
                color=source.color if source else "#fff5e4",
                intensity=source.intensity if source else 1.2,
            ))
        self._rebuild_room_boundaries(sg)
        self.parser.fit_furniture_to_rooms(sg)
        sg.notes.append(f"Split room '{room.name}' into two rooms.")
        return self._build_and_export_job(
            job_id=job_id, job_dir=job_dir, sg=sg, preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0, scene_graph_ms=2.0,
        )

    def merge_rooms(self, *, job_id: str, room_id_a: str, room_id_b: str) -> SynthesisResult:
        from shapely.geometry import Polygon

        job_dir = self.settings.outputs_path / job_id
        result_file = job_dir / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"Job {job_id} not found")
        prev = SynthesisResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        sg = prev.scene_graph
        room_a = next((item for item in sg.rooms if item.id == room_id_a), None)
        room_b = next((item for item in sg.rooms if item.id == room_id_b), None)
        if room_a is None or room_b is None or room_a.id == room_b.id:
            raise ValueError("Choose two different existing rooms to merge.")
        shape_a = Polygon([(point.x, point.y) for point in room_a.polygon]).buffer(0)
        shape_b = Polygon([(point.x, point.y) for point in room_b.polygon]).buffer(0)
        merged = shape_a.union(shape_b)
        if merged.geom_type != "Polygon" or merged.area < 1.0:
            raise ValueError("Only rooms that touch can be merged.")
        room_a.polygon = [Point2D(x=x, y=y) for x, y in list(merged.exterior.coords)[:-1]]
        room_a.center = Point2D(x=merged.centroid.x, y=merged.centroid.y)
        room_a.area_sqm = round(merged.area, 2)
        room_a.name = f"{room_a.name} + {room_b.name}"
        sg.rooms = [item for item in sg.rooms if item.id != room_b.id]
        for item in sg.furniture:
            if item.room_id == room_b.id:
                item.room_id = room_a.id
        sg.lights = [item for item in sg.lights if item.room_id != room_b.id]
        self._rebuild_room_boundaries(sg)
        self.parser.fit_furniture_to_rooms(sg)
        sg.notes.append(f"Merged rooms '{room_a.name}' and '{room_b.name}'.")
        return self._build_and_export_job(
            job_id=job_id, job_dir=job_dir, sg=sg, preview_url=prev.floorplan_preview_url,
            parsing_ms=1.0, scene_graph_ms=2.0,
        )

    def _rebuild_room_boundaries(self, sg: SceneGraph) -> None:
        points = [point for room in sg.rooms for point in room.polygon]
        width = max(6.0, max(point.x for point in points))
        depth = max(6.0, max(point.y for point in points))
        sg.walls = self.parser._walls_from_rooms(sg.rooms, width, depth)
        for opening in [*sg.doors, *sg.windows]:
            nearest = None
            for wall in sg.walls:
                dx = wall.end.x - wall.start.x
                dy = wall.end.y - wall.start.y
                length2 = dx * dx + dy * dy or 1.0
                t = max(0.0, min(1.0, ((opening.center.x - wall.start.x) * dx + (opening.center.y - wall.start.y) * dy) / length2))
                x = wall.start.x + t * dx
                y = wall.start.y + t * dy
                distance = (opening.center.x - x) ** 2 + (opening.center.y - y) ** 2
                if nearest is None or distance < nearest[0]:
                    nearest = (distance, wall, x, y)
            if nearest:
                _, wall, x, y = nearest
                opening.wall_id = wall.id
                opening.center = Point2D(x=round(x, 3), y=round(y, 3))
        sg.bounds_meters = [round(width, 2), round(depth, 2)]

    def _build_and_export_job(
        self,
        *,
        job_id: str,
        job_dir: Path,
        sg: SceneGraph,
        preview_url: str | None,
        parsing_ms: float,
        scene_graph_ms: float,
        use_external_assets: bool = False,
        use_remote_textures: bool = False,
        use_xatlas: bool = False,
    ) -> SynthesisResult:
        textures_dir = job_dir / "textures"
        exports_dir = job_dir / "exports"
        assets_dir = job_dir / "assets"
        splat_path = exports_dir / "scene_splats.ply"

        # Module 2: Geometry + Gaussian Splatting
        t_geom_start = time.perf_counter()
        scene, mesh_materials, splat_summary = self.geometry.build_scene(
            sg,
            assets_dir=assets_dir,
            splat_path=splat_path,
            splat_url=f"/outputs/{job_id}/exports/scene_splats.ply",
            use_external_assets=use_external_assets,
        )
        t_geom_end = time.perf_counter()

        # Module 3: PBR Material Synthesis
        mat_names = set(mesh_materials.values()) | {"plaster_warm", "wood_oak", "glass_railing"}
        material_specs = self.materials.synthesize_all(
            material_names=mat_names,
            style_preset=sg.style_preset,
            textures_dir=textures_dir,
            url_prefix=f"/outputs/{job_id}/textures",
            use_remote_textures=use_remote_textures,
        )
        t_pbr_end = time.perf_counter()

        # Module 2/4: Export GLB, GLTF, OBJ, PLY
        exports = self.exporter.apply_pbr_and_export(
            scene=scene,
            mesh_materials=mesh_materials,
            material_specs=material_specs,
            textures_dir=textures_dir,
            exports_dir=exports_dir,
            export_url_prefix=f"/outputs/{job_id}/exports",
            use_xatlas=use_xatlas,
        )
        exports["splats_ply"] = splat_summary.ply_url
        t_exp_end = time.perf_counter()

        geom_ms = (t_geom_end - t_geom_start) * 1000.0
        pbr_ms = (t_pbr_end - t_geom_end) * 1000.0
        export_ms = (t_exp_end - t_pbr_end) * 1000.0
        total_ms = parsing_ms + scene_graph_ms + geom_ms + pbr_ms + export_ms
        manual_baseline_min = max(120.0, len(sg.rooms) * 45.0)
        speedup = round((manual_baseline_min * 60.0 * 1000.0) / max(total_ms, 1.0), 1)

        timings = StageTimings(
            parsing_ms=round(parsing_ms, 1),
            scene_graph_ms=round(scene_graph_ms, 1),
            geometry_ms=round(geom_ms, 1),
            pbr_ms=round(pbr_ms, 1),
            export_ms=round(export_ms, 1),
            total_ms=round(total_ms, 1),
            manual_cad_baseline_minutes=manual_baseline_min,
            speedup_factor=speedup,
        )
        metrics = self.evaluator.evaluate(
            sg=sg,
            scene=scene,
            materials=material_specs,
            splat_summary=splat_summary,
            timings=timings,
        )

        # Persist scene_graph.json & result.json
        sg_path = exports_dir / "scene_graph.json"
        sg_path.write_text(sg.model_dump_json(indent=2), encoding="utf-8")
        exports["scene_graph"] = f"/outputs/{job_id}/exports/scene_graph.json"

        providers_used: dict[str, Any] = {
            "parser": sg.parser_backend,
            "geometry": "trimesh_procedural + 3dgs_ply" + (" + external_glb" if use_external_assets else ""),
            "materials": "huggingface_diffusion" if (use_remote_textures and self.registry.huggingface.is_configured()) else "procedural_pbr",
            "exporter": "trimesh_gltf_obj_ply" + (" + xatlas" if use_xatlas else ""),
        }

        result = SynthesisResult(
            job_id=job_id,
            scene_graph=sg,
            materials=material_specs,
            gaussian_splat=splat_summary,
            exports=exports,
            metrics=metrics,
            providers_used=providers_used,
            floorplan_preview_url=preview_url,
        )
        (job_dir / "result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return result
