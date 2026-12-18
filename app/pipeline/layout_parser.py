from __future__ import annotations

import io
import math
import re
import uuid
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from PIL import Image

from app.adapters.base import AdapterRegistry
from app.pipeline.architectural_symbols import (
    ARCHITECTURAL_DEFAULTS,
    DEFAULT_ROOM_SPECS,
    classify_architectural_label,
)
from app.schemas.scene_graph import (
    DoorOpening,
    FurnitureItem,
    LightNode,
    Point2D,
    RoomNode,
    SceneGraph,
    WallSegment,
    WindowOpening,
)


ROOM_COLORS: dict[str, str] = {
    k: v.color_hint for k, v in DEFAULT_ROOM_SPECS.items()
}

ROOM_FLOOR_MATERIALS: dict[str, str] = {
    k: v.floor_material for k, v in DEFAULT_ROOM_SPECS.items()
}


@dataclass
class CVExtractionResult:
    bounds_meters: tuple[float, float]
    rooms: list[RoomNode]
    walls: list[WallSegment]
    doors: list[DoorOpening]
    windows: list[WindowOpening]
    hints: dict[str, Any]


def _dist(a: Point2D, b: Point2D) -> float:
    return math.hypot(b.x - a.x, b.y - a.y)


def _poly_area(pts: list[Point2D]) -> float:
    if len(pts) < 3:
        return 0.0
    s = 0.0
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        s += pts[i].x * pts[j].y - pts[j].x * pts[i].y
    return abs(s) * 0.5


def _rect_poly(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [
        Point2D(x=round(x0, 3), y=round(y0, 3)),
        Point2D(x=round(x1, 3), y=round(y0, 3)),
        Point2D(x=round(x1, 3), y=round(y1, 3)),
        Point2D(x=round(x0, 3), y=round(y1, 3)),
    ]


def _orthogonalize_outline(points: np.ndarray) -> list[tuple[float, float]]:
    """Reduce raster contour wobble while keeping room corners on 90-degree axes."""
    vertices = [(float(point[0]), float(point[1])) for point in points]
    if len(vertices) < 4:
        return vertices
    aligned: list[tuple[float, float]] = []
    count = len(vertices)
    for i, current in enumerate(vertices):
        previous = vertices[(i - 1) % count]
        following = vertices[(i + 1) % count]
        previous_horizontal = abs(current[0] - previous[0]) >= abs(current[1] - previous[1])
        next_horizontal = abs(following[0] - current[0]) >= abs(following[1] - current[1])
        if previous_horizontal and not next_horizontal:
            aligned.append((following[0], previous[1]))
        elif not previous_horizontal and next_horizontal:
            aligned.append((previous[0], following[1]))
        else:
            aligned.append(current)

    cleaned: list[tuple[float, float]] = []
    for point in aligned:
        if not cleaned or math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) >= 3.0:
            cleaned.append(point)
    if len(cleaned) > 3 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) < 3.0:
        cleaned.pop()

    changed = True
    while changed and len(cleaned) > 4:
        changed = False
        for i in range(len(cleaned)):
            a = cleaned[(i - 1) % len(cleaned)]
            b = cleaned[i]
            c = cleaned[(i + 1) % len(cleaned)]
            cross = abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
            if cross < 4.0:
                cleaned.pop(i)
                changed = True
                break
    return cleaned if len(cleaned) >= 4 else vertices


class LayoutParser:
    """Module 1: Converts 2D floor plans (Image/PDF/DXF) or text prompts into a SceneGraph."""

    def __init__(self, registry: AdapterRegistry) -> None:
        self.registry = registry

    def parse(
        self,
        *,
        prompt: str | None = None,
        file_bytes: bytes | None = None,
        filename: str | None = None,
        style_preset: str = "modern_warm",
        provider: str = "auto",
    ) -> tuple[SceneGraph, Image.Image | None]:
        """Parse either an uploaded file or text prompt into a normalized SceneGraph."""
        preview_img: Image.Image | None = None

        if file_bytes and filename:
            ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
            if ext == "dxf":
                sg = self._parse_dxf(file_bytes, filename, style_preset)
                return self._finalize_scene_graph(sg), None

            if ext == "pdf":
                img_bytes, preview_img = self._rasterize_pdf(file_bytes)
                mime_type = "image/png"
                source_type = "floorplan_pdf"
            else:
                img_bytes = file_bytes
                preview_img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
                mime_type = "image/png" if ext == "png" else "image/jpeg"
                source_type = "floorplan_image"

            cv_res = self._analyze_floorplan_cv(preview_img)
            adapters = self.registry.get_scene_adapters(provider)
            failures: list[str] = []
            for adapter in adapters:
                try:
                    sg = adapter.parse_floorplan(
                        img_bytes,
                        mime_type,
                        style_preset,
                        cv_hints=cv_res.hints,
                    )
                    sg.source_type = source_type
                    return self._finalize_scene_graph(sg), preview_img
                except Exception as exc:
                    failures.append(f"{adapter.provider_id}: {exc}")

            if failures:
                cv_note = f"API adapter(s) fell back to local CV solver ({'; '.join(failures)})."
            else:
                cv_note = "Parsed locally with OpenCV structural wall & room region segmentation."

            sg = self._scene_graph_from_cv(
                cv_res,
                title=f"Floor Plan: {filename}",
                source_type=source_type,
                style_preset=style_preset,
                note=cv_note,
            )
            return self._finalize_scene_graph(sg), preview_img

        # Text prompt path
        clean_prompt = (prompt or "3-bedroom modern apartment floor plan").strip()
        for adapter in self.registry.get_scene_adapters(provider):
            try:
                sg = adapter.parse_text_prompt(clean_prompt, style_preset)
                return self._finalize_scene_graph(sg), None
            except Exception:
                continue

        sg = self._synthesize_from_prompt(clean_prompt, style_preset)
        return self._finalize_scene_graph(sg), None

    def _rasterize_pdf(self, pdf_bytes: bytes) -> tuple[bytes, Image.Image]:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(pdf_bytes)
        page = pdf[0]
        pil_img = page.render(scale=2.2).to_pil().convert("RGB")
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return buf.getvalue(), pil_img

    def _parse_dxf(self, dxf_bytes: bytes, filename: str, style_preset: str) -> SceneGraph:
        import ezdxf

        doc = ezdxf.read(io.StringIO(dxf_bytes.decode("utf-8", errors="ignore")))
        msp = doc.modelspace()
        raw_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
        labels: list[tuple[str, float, float]] = []

        for entity in msp:
            etype = entity.dxftype()
            if etype == "LINE":
                s = entity.dxf.start
                e = entity.dxf.end
                raw_lines.append(((float(s.x), float(s.y)), (float(e.x), float(e.y))))
            elif etype in {"LWPOLYLINE", "POLYLINE"}:
                pts = [(float(p[0]), float(p[1])) for p in entity.get_points()]
                for i in range(len(pts) - 1):
                    raw_lines.append((pts[i], pts[i + 1]))
                if getattr(entity, "closed", False) and len(pts) > 2:
                    raw_lines.append((pts[-1], pts[0]))
            elif etype in {"TEXT", "MTEXT"}:
                txt = entity.dxf.text if etype == "TEXT" else entity.text
                pos = entity.dxf.insert
                labels.append((str(txt).strip(), float(pos.x), float(pos.y)))

        if not raw_lines:
            return self._synthesize_from_prompt(f"CAD floor plan {filename}", style_preset)

        xs = [p[0] for seg in raw_lines for p in seg]
        ys = [p[1] for seg in raw_lines for p in seg]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span = max(max_x - min_x, max_y - min_y, 1e-3)
        # Normalize large CAD units (mm/cm/ft) to ~13m envelope if huge
        scale = 1.0 if 4.0 <= span <= 40.0 else (13.0 / span)

        walls: list[WallSegment] = []
        for idx, (p1, p2) in enumerate(raw_lines[:220]):
            sx, sy = (p1[0] - min_x) * scale, (max_y - p1[1]) * scale
            ex, ey = (p2[0] - min_x) * scale, (max_y - p2[1]) * scale
            if math.hypot(ex - sx, ey - sy) >= 0.35:
                walls.append(
                    WallSegment(
                        id=f"wall_{idx + 1}",
                        start=Point2D(x=round(sx, 3), y=round(sy, 3)),
                        end=Point2D(x=round(ex, 3), y=round(ey, 3)),
                    )
                )

        width_m = round(max((max_x - min_x) * scale, 6.0), 2)
        depth_m = round(max((max_y - min_y) * scale, 6.0), 2)
        rooms: list[RoomNode] = []
        for idx, (txt, lx, ly) in enumerate(labels[:12]):
            rx = (lx - min_x) * scale
            ry = (max_y - ly) * scale
            rtype = self._classify_room_name(txt)
            rooms.append(
                RoomNode(
                    id=f"room_{idx + 1}",
                    name=txt or f"Room {idx + 1}",
                    room_type=rtype,
                    polygon=_rect_poly(max(0, rx - 1.6), max(0, ry - 1.4), min(width_m, rx + 1.6), min(depth_m, ry + 1.4)),
                    center=Point2D(x=round(rx, 2), y=round(ry, 2)),
                    area_sqm=10.0,
                    floor_material=ROOM_FLOOR_MATERIALS.get(rtype, "oak_hardwood"),
                    color_hint=ROOM_COLORS.get(rtype, "#e8dcc4"),
                )
            )
        if not rooms:
            rooms.append(
                RoomNode(
                    id="room_1",
                    name="Main Space",
                    room_type="living_room",
                    polygon=_rect_poly(0.0, 0.0, width_m, depth_m),
                    center=Point2D(x=round(width_m / 2, 2), y=round(depth_m / 2, 2)),
                    area_sqm=round(width_m * depth_m, 2),
                )
            )

        return SceneGraph(
            scene_id=f"scene_{uuid.uuid4().hex[:8]}",
            title=f"CAD Plan: {filename}",
            source_type="floorplan_dxf",
            style_preset=style_preset,
            bounds_meters=[width_m, depth_m],
            rooms=rooms,
            walls=walls,
            parser_backend="local_ezdxf",
            notes=["Vectorized wall segments and text annotations from DXF."],
        )

    def _analyze_floorplan_cv(self, pil_img: Image.Image) -> CVExtractionResult:
        """Universal OpenCV parser for arbitrary Google floor plans (B&W CAD, colored, illustrated)."""
        rgb = np.array(pil_img)
        h, w = rgb.shape[:2]

        # Normalize working resolution to ~1024px along longest edge
        scale_px = 1024.0 / max(h, w)
        work_w = max(320, int(w * scale_px))
        work_h = max(320, int(h * scale_px))
        work_rgb = cv2.resize(rgb, (work_w, work_h), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2HSV)

        sat = hsv[:, :, 1]
        is_bw_blueprint = float(np.mean(sat)) < 22.0

        # Structural wall mask: adapt threshold for B&W CAD vs colored/illustrated plans
        if is_bw_blueprint:
            dark_mask = (gray < 175).astype(np.uint8) * 255
        else:
            dark_mask = ((gray < 160) & (sat < 85)).astype(np.uint8) * 255

        # Close tiny breaks in double-line / hatched walls
        wall_mask = cv2.morphologyEx(dark_mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8), iterations=1)

        # Bridge door openings to locate the main building shell (ignoring legend/title blocks)
        bridge_k = max(15, int(min(work_w, work_h) * 0.022))
        if bridge_k % 2 == 0:
            bridge_k += 1
        ys_nz, xs_nz = np.where(wall_mask > 0)
        if len(xs_nz) > 200:
            bridged = cv2.dilate(wall_mask, np.ones((bridge_k, bridge_k), np.uint8), iterations=1)
            num_labels, labels_cc, stats, centroids = cv2.connectedComponentsWithStats(bridged)
            if num_labels > 1:
                best_lbl = 1
                best_score = -1.0
                img_cx, img_cy = work_w * 0.5, work_h * 0.46
                max_dist = math.hypot(work_w, work_h) * 0.5
                for lbl in range(1, num_labels):
                    lx, ly, lw, lh, area = [int(v) for v in stats[lbl][:5]]
                    if area < (work_w * work_h) * 0.03:
                        continue
                    cx_l, cy_l = float(centroids[lbl][0]), float(centroids[lbl][1])
                    dist_norm = math.hypot(cx_l - img_cx, cy_l - img_cy) / max(max_dist, 1.0)
                    # Penalize bottom legend/title strips (y > 76% with wide low height)
                    bottom_penalty = 0.25 if (ly > work_h * 0.75 and lh < work_h * 0.25) else 1.0
                    score = float(area) * (1.4 - dist_norm) * bottom_penalty
                    if score > best_score:
                        best_score = score
                        best_lbl = lbl
                bx, by, bw, bh = [int(v) for v in stats[best_lbl][:4]]
                shell_mask = (labels_cc == best_lbl).astype(np.uint8) * 255
            else:
                bx, by, bw, bh = int(xs_nz.min()), int(ys_nz.min()), int(xs_nz.max() - xs_nz.min()), int(ys_nz.max() - ys_nz.min())
                shell_mask = wall_mask
        else:
            bx, by, bw, bh = int(work_w * 0.1), int(work_h * 0.1), int(work_w * 0.8), int(work_h * 0.8)
            shell_mask = np.zeros_like(wall_mask)

        # Apply architectural default building span when explicit dimensions aren't parsed
        default_span = ARCHITECTURAL_DEFAULTS["default_building_span_m"]
        longest_px = max(bw, bh, 100)
        m_per_px = default_span / float(longest_px)
        width_m = round(float(bw * m_per_px), 2)
        depth_m = round(float(bh * m_per_px), 2)

        # Seal door gaps inside building shell to segment rooms
        sealed_walls = cv2.bitwise_and(wall_mask, shell_mask)
        # Close typical door gaps without merging adjoining rooms; 1.5% left many
        # rooms connected on plans with wide door openings.
        seal_k = max(15, int(max(bw, bh) * 0.02))
        if seal_k % 2 == 0:
            seal_k += 1
        sealed_for_rooms = cv2.dilate(sealed_walls, np.ones((seal_k, seal_k), np.uint8), iterations=1)

        interior_space = np.zeros_like(sealed_for_rooms)
        interior_space[by : by + bh, bx : bx + bw] = 255
        interior_space = cv2.bitwise_and(interior_space, cv2.bitwise_not(sealed_for_rooms))

        n_rooms, r_labels, r_stats, r_centroids = cv2.connectedComponentsWithStats(interior_space)
        walls = self._extract_orthogonal_walls(sealed_walls, bx, by, bw, bh, m_per_px, width_m, depth_m)
        if len(walls) < 5:
            walls = []

        detected_rooms: list[RoomNode] = []
        total_building_area = max(bw * bh, 1)

        candidate_regions: list[tuple[int, int, int, int, int, float, float, int]] = []
        for idx in range(1, n_rooms):
            rx, ry, rw, rh, area_px = [int(v) for v in r_stats[idx]]
            if area_px < total_building_area * 0.010:
                continue
            if rw < 30 or rh < 30:
                continue
            # Ignore outer background border if connected component touches all 4 edges
            if rw > bw * 0.94 and rh > bh * 0.94:
                continue
            cx_norm = (r_centroids[idx][0] - bx) / max(bw, 1)
            cy_norm = (r_centroids[idx][1] - by) / max(bh, 1)
            candidate_regions.append((rx, ry, rx + rw, ry + rh, area_px, cx_norm, cy_norm, idx))

        # Sort top-to-bottom, left-to-right
        candidate_regions.sort(key=lambda r: (round(r[6], 1), r[5]))

        used_names: dict[str, int] = {}
        for idx, (x0, y0, x1, y1, area_px, cx_norm, cy_norm, component_id) in enumerate(candidate_regions[:16]):
            component_mask = (r_labels == component_id).astype(np.uint8) * 255
            contours, _ = cv2.findContours(component_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            contour = max(contours, key=cv2.contourArea) if contours else None
            if contour is not None:
                perimeter = cv2.arcLength(contour, True)
                outline = cv2.approxPolyDP(contour, max(3.0, perimeter * 0.035), True).reshape(-1, 2)
            else:
                outline = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.int32)
            if len(outline) < 4:
                outline = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.int32)
            outline = _orthogonalize_outline(outline)
            polygon = [
                Point2D(x=round((float(point[0]) - bx) * m_per_px, 3), y=round((float(point[1]) - by) * m_per_px, 3))
                for point in outline
            ]
            if walls:
                snapped: list[Point2D] = []
                for point in polygon:
                    x_candidates = [
                        wall.start.x
                        for wall in walls
                        if abs(wall.end.x - wall.start.x) < 0.08
                        and min(wall.start.y, wall.end.y) - 0.25 <= point.y <= max(wall.start.y, wall.end.y) + 0.25
                        and abs(wall.start.x - point.x) <= 0.25
                    ]
                    y_candidates = [
                        wall.start.y
                        for wall in walls
                        if abs(wall.end.y - wall.start.y) < 0.08
                        and min(wall.start.x, wall.end.x) - 0.25 <= point.x <= max(wall.start.x, wall.end.x) + 0.25
                        and abs(wall.start.y - point.y) <= 0.25
                    ]
                    snapped.append(Point2D(
                        x=min(x_candidates, key=lambda value: abs(value - point.x)) if x_candidates else point.x,
                        y=min(y_candidates, key=lambda value: abs(value - point.y)) if y_candidates else point.y,
                    ))
                polygon = snapped
            mx0 = (x0 - bx) * m_per_px
            my0 = (y0 - by) * m_per_px
            mx1 = (x1 - bx) * m_per_px
            my1 = (y1 - by) * m_per_px
            bbox_area_sqm = round(max((mx1 - mx0) * (my1 - my0), 1.5), 2)

            roi_hsv = hsv[y0:y1, x0:x1]
            roi_gray = gray[y0:y1, x0:x1]
            mean_h = float(np.mean(roi_hsv[:, :, 0])) if roi_hsv.size else 20.0
            mean_s = float(np.mean(roi_hsv[:, :, 1])) if roi_hsv.size else 20.0
            mean_v = float(np.mean(roi_hsv[:, :, 2])) if roi_hsv.size else 220.0
            # Hough detects bed and cabinet linework as false stair treads on many plans.
            # Avoid labeling rooms as staircases unless the stair symbol is strongly elongated.
            aspect = (mx1 - mx0) / max(my1 - my0, 0.1)
            has_stairs = self._detect_stair_pattern(roi_gray) and min(aspect, 1.0 / max(aspect, 0.01)) < 0.28

            rtype = self._infer_room_type_from_features(
                area_sqm=bbox_area_sqm,
                cx_norm=cx_norm,
                cy_norm=cy_norm,
                mean_h=mean_h,
                mean_s=mean_s,
                mean_v=mean_v,
                    aspect=aspect,
                has_stairs=has_stairs,
            )
            base_name = self._pretty_room_name(rtype)
            used_names[base_name] = used_names.get(base_name, 0) + 1
            rname = base_name if used_names[base_name] == 1 else f"{base_name} {used_names[base_name]}"
            spec = DEFAULT_ROOM_SPECS.get(rtype, DEFAULT_ROOM_SPECS["living_room"])

            polygon_area = abs(sum(
                polygon[i].x * polygon[(i + 1) % len(polygon)].y
                - polygon[(i + 1) % len(polygon)].x * polygon[i].y
                for i in range(len(polygon))
            )) * 0.5
            area_sqm = round(max(polygon_area, 1.0), 2)

            detected_rooms.append(
                RoomNode(
                    id=f"room_{idx + 1}",
                    name=rname,
                    room_type=rtype,
                    polygon=polygon,
                    center=Point2D(
                        x=round(float(r_centroids[component_id][0] - bx) * m_per_px, 2),
                        y=round(float(r_centroids[component_id][1] - by) * m_per_px, 2),
                    ),
                    area_sqm=area_sqm,
                    floor_material=spec.floor_material,
                    ceiling_height=spec.ceiling_height_m,
                    color_hint=spec.color_hint,
                )
            )

        # Guarantee at least 3 usable rooms even on noisy/open-plan images
        if len(detected_rooms) < 3:
            detected_rooms = self._subdivide_fallback_rooms(width_m, depth_m)

        if len(walls) < 5:
            walls = self._walls_from_rooms(detected_rooms, width_m, depth_m)

        doors, windows = self._generate_openings_for_walls(walls, detected_rooms, width_m, depth_m)

        hints = {
            "image_size_px": [w, h],
            "is_bw_blueprint": is_bw_blueprint,
            "building_bbox_px": [bx, by, bw, bh],
            "estimated_bounds_meters": [width_m, depth_m],
            "defaults_applied": ARCHITECTURAL_DEFAULTS,
            "detected_room_count": len(detected_rooms),
            "detected_wall_count": len(walls),
            "room_centers": [{"name": r.name, "x": r.center.x, "y": r.center.y, "area_sqm": r.area_sqm} for r in detected_rooms],
        }
        return CVExtractionResult(
            bounds_meters=(width_m, depth_m),
            rooms=detected_rooms,
            walls=walls,
            doors=doors,
            windows=windows,
            hints=hints,
        )

    def _detect_stair_pattern(self, roi_gray: np.ndarray) -> bool:
        """Detect parallel stair tread lines inside a room ROI (Planner 5D stair symbol)."""
        if roi_gray.size == 0 or min(roi_gray.shape[:2]) < 36:
            return False
        edges = cv2.Canny(roi_gray, 60, 160)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=22, minLineLength=18, maxLineGap=6)
        if lines is None:
            return False
        horiz_ys: list[int] = []
        vert_xs: list[int] = []
        for x1, y1, x2, y2 in np.reshape(lines, (-1, 4)):
            if abs(y2 - y1) <= 2 and abs(x2 - x1) >= 16:
                horiz_ys.append(int((y1 + y2) * 0.5))
            elif abs(x2 - x1) <= 2 and abs(y2 - y1) >= 16:
                vert_xs.append(int((x1 + x2) * 0.5))
        # Count distinct clustered tread positions
        def _count_clusters(vals: list[int]) -> int:
            if len(vals) < 5:
                return 0
            vals.sort()
            clusters = 1
            for i in range(1, len(vals)):
                if vals[i] - vals[i - 1] >= 4:
                    clusters += 1
            return clusters

        return _count_clusters(horiz_ys) >= 6 or _count_clusters(vert_xs) >= 6

    def _subdivide_fallback_rooms(self, width_m: float, depth_m: float) -> list[RoomNode]:
        """Fallback architectural room grid using default dimensions if walls are unclosed."""
        mx = round(width_m * 0.52, 2)
        my = round(depth_m * 0.52, 2)
        specs = [
            ("room_1", "Living & Dining", "living_room", 0.0, 0.0, mx, my),
            ("room_2", "Kitchen", "kitchen", mx, 0.0, width_m, my),
            ("room_3", "Primary Bedroom", "primary_bedroom", 0.0, my, mx, depth_m),
            ("room_4", "Bedroom 2", "bedroom", mx, my, width_m, depth_m),
        ]
        rooms: list[RoomNode] = []
        for rid, rname, rtype, x0, y0, x1, y1 in specs:
            dspec = DEFAULT_ROOM_SPECS[rtype]
            rooms.append(
                RoomNode(
                    id=rid,
                    name=rname,
                    room_type=rtype,
                    polygon=_rect_poly(x0, y0, x1, y1),
                    center=Point2D(x=round((x0 + x1) * 0.5, 2), y=round((y0 + y1) * 0.5, 2)),
                    area_sqm=round((x1 - x0) * (y1 - y0), 2),
                    floor_material=dspec.floor_material,
                    ceiling_height=dspec.ceiling_height_m,
                    color_hint=dspec.color_hint,
                )
            )
        return rooms

    def _extract_orthogonal_walls(
        self,
        wall_mask: np.ndarray,
        bx: int,
        by: int,
        bw: int,
        bh: int,
        m_per_px: float,
        width_m: float,
        depth_m: float,
    ) -> list[WallSegment]:
        roi = wall_mask[by : by + bh, bx : bx + bw]
        edges = cv2.Canny(roi, 50, 150)
        lines = cv2.HoughLinesP(
            edges,
            rho=1,
            theta=np.pi / 180.0,
            threshold=35,
            minLineLength=max(24, int(min(bw, bh) * 0.06)),
            maxLineGap=14,
        )
        raw_segs: list[tuple[float, float, float, float]] = []
        if lines is not None:
            for item in np.reshape(lines, (-1, 4)):
                x1, y1, x2, y2 = [int(v) for v in item]
                dx, dy = abs(x2 - x1), abs(y2 - y1)
                if dx > dy * 3:
                    y_mid = (y1 + y2) * 0.5
                    raw_segs.append((min(x1, x2) * m_per_px, y_mid * m_per_px, max(x1, x2) * m_per_px, y_mid * m_per_px))
                elif dy > dx * 3:
                    x_mid = (x1 + x2) * 0.5
                    raw_segs.append((x_mid * m_per_px, min(y1, y2) * m_per_px, x_mid * m_per_px, max(y1, y2) * m_per_px))

        merged = self._merge_collinear_segments(raw_segs)
        walls: list[WallSegment] = []
        for idx, (x1, y1, x2, y2) in enumerate(merged[:80]):
            is_ext = (
                x1 < 0.35 or y1 < 0.35 or x2 > width_m - 0.35 or y2 > depth_m - 0.35
            )
            walls.append(
                WallSegment(
                    id=f"wall_{idx + 1}",
                    start=Point2D(x=round(x1, 3), y=round(y1, 3)),
                    end=Point2D(x=round(x2, 3), y=round(y2, 3)),
                    thickness=0.20 if is_ext else 0.14,
                    is_exterior=is_ext,
                )
            )
        return walls

    def _merge_collinear_segments(
        self,
        segs: list[tuple[float, float, float, float]],
        tol: float = 0.28,
    ) -> list[tuple[float, float, float, float]]:
        horiz: list[tuple[float, float, float]] = []
        vert: list[tuple[float, float, float]] = []
        for x1, y1, x2, y2 in segs:
            if abs(y2 - y1) < 0.05:
                horiz.append((y1, min(x1, x2), max(x1, x2)))
            elif abs(x2 - x1) < 0.05:
                vert.append((x1, min(y1, y2), max(y1, y2)))

        out: list[tuple[float, float, float, float]] = []
        # Cluster horizontal
        horiz.sort(key=lambda s: (s[0], s[1]))
        for y, a, b in horiz:
            placed = False
            for i, (ox1, oy1, ox2, oy2) in enumerate(out):
                if abs(oy1 - oy2) < 0.05 and abs(oy1 - y) <= tol and not (b < ox1 - 0.35 or a > ox2 + 0.35):
                    out[i] = (min(ox1, a), (oy1 + y) * 0.5, max(ox2, b), (oy2 + y) * 0.5)
                    placed = True
                    break
            if not placed and (b - a) >= 0.7:
                out.append((a, y, b, y))

        # Cluster vertical
        vert_out: list[tuple[float, float, float, float]] = []
        vert.sort(key=lambda s: (s[0], s[1]))
        for x, a, b in vert:
            placed = False
            for i, (ox1, oy1, ox2, oy2) in enumerate(vert_out):
                if abs(ox1 - ox2) < 0.05 and abs(ox1 - x) <= tol and not (b < oy1 - 0.35 or a > oy2 + 0.35):
                    vert_out[i] = ((ox1 + x) * 0.5, min(oy1, a), (ox2 + x) * 0.5, max(oy2, b))
                    placed = True
                    break
            if not placed and (b - a) >= 0.7:
                vert_out.append((x, a, x, b))

        return out + vert_out

    def _walls_from_rooms(self, rooms: list[RoomNode], width_m: float, depth_m: float) -> list[WallSegment]:
        segs: list[tuple[float, float, float, float]] = [
            (0.0, 0.0, width_m, 0.0),
            (width_m, 0.0, width_m, depth_m),
            (width_m, depth_m, 0.0, depth_m),
            (0.0, depth_m, 0.0, 0.0),
        ]
        for r in rooms:
            if r.room_type in {"floor_zone", "tile_zone"}:
                continue
            pts = r.polygon
            for i in range(len(pts)):
                a, b = pts[i], pts[(i + 1) % len(pts)]
                segs.append((a.x, a.y, b.x, b.y))
        merged = self._merge_collinear_segments(segs, tol=0.22)
        return [
            WallSegment(
                id=f"wall_{i + 1}",
                start=Point2D(x=round(x1, 3), y=round(y1, 3)),
                end=Point2D(x=round(x2, 3), y=round(y2, 3)),
                is_exterior=(x1 < 0.25 or y1 < 0.25 or x2 > width_m - 0.25 or y2 > depth_m - 0.25),
            )
            for i, (x1, y1, x2, y2) in enumerate(merged)
        ]

    def _infer_room_type_from_features(
        self,
        *,
        area_sqm: float,
        cx_norm: float,
        cy_norm: float,
        mean_h: float,
        mean_s: float,
        mean_v: float,
        aspect: float,
        has_stairs: bool = False,
    ) -> str:
        if has_stairs and area_sqm < 18.0:
            return "staircase"
        # Cool blue-tinted wet zones -> bathroom / toilet
        if 82.0 <= mean_h <= 118.0 and mean_s >= 18.0:
            return "bathroom"
        # Neutral grey exterior strip -> balcony / porch
        if (cy_norm < 0.25 or cy_norm > 0.78) and mean_s < 18.0 and mean_v < 222.0 and aspect > 1.3:
            return "balcony" if cy_norm < 0.35 else "porch"
        if area_sqm >= 18.0:
            return "living_room"
        if area_sqm < 4.5 and cy_norm > 0.70:
            return "entry"
        if area_sqm < 4.5:
            return "closet"
        if cx_norm > 0.62 and cy_norm < 0.42:
            return "primary_bedroom"
        if 0.35 <= cx_norm <= 0.68 and 0.35 <= cy_norm <= 0.68:
            return "kitchen"
        if 0.35 <= cx_norm <= 0.65 and cy_norm < 0.32:
            return "dining_area"
        if area_sqm >= 8.0:
            return "bedroom"
        return "hallway"

    def _classify_room_name(self, label: str) -> str:
        return classify_architectural_label(label)

    def _pretty_room_name(self, rtype: str) -> str:
        return {
            "living_room": "Living Room",
            "drawing_room": "Drawing Room",
            "dining_area": "Dining Area",
            "kitchen": "Kitchen",
            "primary_bedroom": "Primary Bedroom",
            "bedroom": "Bedroom",
            "bathroom": "Bathroom / WC",
            "balcony": "Balcony",
            "terrace": "Terrace",
            "porch": "Porch",
            "carport": "Carport",
            "staircase": "Staircase",
            "lobby": "Lobby",
            "entry": "Entry",
            "passage": "Passage",
            "hallway": "Hallway",
            "closet": "Closet / Wardrobe",
            "dressing": "Dressing Room",
            "study": "Study / Office",
            "puja": "Puja Room",
            "store": "Store Room",
            "wash_area": "Wash Area",
            "double_height": "Double Height Hall",
        }.get(rtype, rtype.replace("_", " ").title())

    def _generate_openings_for_walls(
        self,
        walls: list[WallSegment],
        rooms: list[RoomNode],
        width_m: float,
        depth_m: float,
    ) -> tuple[list[DoorOpening], list[WindowOpening]]:
        doors: list[DoorOpening] = []
        windows: list[WindowOpening] = []
        for idx, wall in enumerate(walls):
            length = _dist(wall.start, wall.end)
            mid = Point2D(
                x=round((wall.start.x + wall.end.x) * 0.5, 3),
                y=round((wall.start.y + wall.end.y) * 0.5, 3),
            )
            if wall.is_exterior and length >= 2.2 and len(windows) < 8:
                windows.append(
                    WindowOpening(
                        id=f"win_{len(windows) + 1}",
                        wall_id=wall.id,
                        center=mid,
                        width=min(1.5, round(length * 0.42, 2)),
                    )
                )
            elif not wall.is_exterior and length >= 1.6 and len(doors) < max(4, len(rooms)):
                doors.append(
                    DoorOpening(
                        id=f"door_{len(doors) + 1}",
                        wall_id=wall.id,
                        center=mid,
                        width=0.90,
                    )
                )
        return doors, windows

    def _scene_graph_from_cv(
        self,
        cv_res: CVExtractionResult,
        *,
        title: str,
        source_type: str,
        style_preset: str,
        note: str,
    ) -> SceneGraph:
        width_m, depth_m = cv_res.bounds_meters
        rooms = cv_res.rooms
        if not rooms:
            rooms = [
                RoomNode(
                    id="room_1",
                    name="Main Room",
                    room_type="living_room",
                    polygon=_rect_poly(0.0, 0.0, width_m, depth_m),
                    center=Point2D(x=round(width_m / 2, 2), y=round(depth_m / 2, 2)),
                    area_sqm=round(width_m * depth_m, 2),
                )
            ]
        return SceneGraph(
            scene_id=f"scene_{uuid.uuid4().hex[:8]}",
            title=title,
            source_type=source_type,  # type: ignore[arg-type]
            style_preset=style_preset,
            bounds_meters=[width_m, depth_m],
            rooms=rooms,
            walls=cv_res.walls,
            doors=cv_res.doors,
            windows=cv_res.windows,
            parser_backend="local_cv_opencv",
            notes=[note],
        )

    def _synthesize_from_prompt(self, prompt: str, style_preset: str) -> SceneGraph:
        """Rule-based spatial architectural layout solver from a natural-language prompt."""
        low = prompt.lower()
        # Detect bedroom count
        bed_match = re.search(r"(\d+)\s*[-\s]?(bed|bedroom|bhk)", low)
        n_beds = int(bed_match.group(1)) if bed_match else (0 if "studio" in low else 2)
        n_beds = max(0, min(n_beds, 4))

        has_balcony = "balcony" in low or "terrace" in low or n_beds >= 2
        has_study = "office" in low or "study" in low
        is_studio = n_beds == 0 or "studio" in low

        if is_studio:
            return self._build_studio_layout(prompt, style_preset, has_balcony)
        if n_beds >= 3:
            return self.build_3bhk_apartment_scene(title=prompt, style_preset=style_preset, source_type="text_prompt")
        return self._build_2bhk_layout(prompt, style_preset, has_balcony, has_study)

    def _build_studio_layout(self, title: str, style_preset: str, has_balcony: bool) -> SceneGraph:
        w, d = 9.0, 7.2
        rooms = [
            RoomNode(
                id="room_living",
                name="Studio Living & Sleep",
                room_type="living_room",
                polygon=_rect_poly(0.0, 1.8 if has_balcony else 0.0, 6.2, d),
                center=Point2D(x=3.1, y=4.5 if has_balcony else 3.6),
                area_sqm=round(6.2 * (d - (1.8 if has_balcony else 0.0)), 2),
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["living_room"],
            ),
            RoomNode(
                id="room_kitchen",
                name="Open Kitchen",
                room_type="kitchen",
                polygon=_rect_poly(6.2, 0.0, w, 4.2),
                center=Point2D(x=7.6, y=2.1),
                area_sqm=11.76,
                floor_material="travertine_tile",
                color_hint=ROOM_COLORS["kitchen"],
            ),
            RoomNode(
                id="room_bath",
                name="Bathroom",
                room_type="bathroom",
                polygon=_rect_poly(6.2, 4.2, w, d),
                center=Point2D(x=7.6, y=5.7),
                area_sqm=8.4,
                floor_material="ceramic_tile",
                color_hint=ROOM_COLORS["bathroom"],
            ),
        ]
        if has_balcony:
            rooms.append(
                RoomNode(
                    id="room_balcony",
                    name="Balcony",
                    room_type="balcony",
                    polygon=_rect_poly(0.0, 0.0, 6.2, 1.8),
                    center=Point2D(x=3.1, y=0.9),
                    area_sqm=11.16,
                    floor_material="stone_paver",
                    color_hint=ROOM_COLORS["balcony"],
                )
            )
        walls = self._walls_from_rooms(rooms, w, d)
        doors, windows = self._generate_openings_for_walls(walls, rooms, w, d)
        return SceneGraph(
            scene_id=f"scene_{uuid.uuid4().hex[:8]}",
            title=title,
            source_type="text_prompt",
            style_preset=style_preset,
            bounds_meters=[w, d],
            rooms=rooms,
            walls=walls,
            doors=doors,
            windows=windows,
            parser_backend="local_spatial_solver",
            notes=["Generated contiguous studio layout from natural-language prompt."],
        )

    def _build_2bhk_layout(self, title: str, style_preset: str, has_balcony: bool, has_study: bool) -> SceneGraph:
        w, d = 11.4, 9.2
        rooms = [
            RoomNode(
                id="room_living",
                name="Living & Dining",
                room_type="living_room",
                polygon=_rect_poly(0.0, 1.8 if has_balcony else 0.0, 6.4, 5.4),
                center=Point2D(x=3.2, y=3.6 if has_balcony else 2.7),
                area_sqm=round(6.4 * (3.6 if has_balcony else 5.4), 2),
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["living_room"],
            ),
            RoomNode(
                id="room_kitchen",
                name="Kitchen",
                room_type="kitchen",
                polygon=_rect_poly(0.0, 5.4, 3.8, d),
                center=Point2D(x=1.9, y=7.3),
                area_sqm=14.44,
                floor_material="travertine_tile",
                color_hint=ROOM_COLORS["kitchen"],
            ),
            RoomNode(
                id="room_bath",
                name="Shared Bath",
                room_type="bathroom",
                polygon=_rect_poly(3.8, 5.4, 6.4, d),
                center=Point2D(x=5.1, y=7.3),
                area_sqm=9.88,
                floor_material="ceramic_tile",
                color_hint=ROOM_COLORS["bathroom"],
            ),
            RoomNode(
                id="room_bed1",
                name="Primary Bedroom",
                room_type="primary_bedroom",
                polygon=_rect_poly(6.4, 0.0, w, 4.8),
                center=Point2D(x=8.9, y=2.4),
                area_sqm=24.0,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["primary_bedroom"],
            ),
            RoomNode(
                id="room_bed2",
                name="Study & Guest Room" if has_study else "Bedroom 2",
                room_type="study" if has_study else "bedroom",
                polygon=_rect_poly(6.4, 4.8, w, d),
                center=Point2D(x=8.9, y=7.0),
                area_sqm=22.0,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["study" if has_study else "bedroom"],
            ),
        ]
        if has_balcony:
            rooms.append(
                RoomNode(
                    id="room_balcony",
                    name="Balcony",
                    room_type="balcony",
                    polygon=_rect_poly(0.0, 0.0, 6.4, 1.8),
                    center=Point2D(x=3.2, y=0.9),
                    area_sqm=11.52,
                    floor_material="stone_paver",
                    color_hint=ROOM_COLORS["balcony"],
                )
            )
        walls = self._walls_from_rooms(rooms, w, d)
        doors, windows = self._generate_openings_for_walls(walls, rooms, w, d)
        return SceneGraph(
            scene_id=f"scene_{uuid.uuid4().hex[:8]}",
            title=title,
            source_type="text_prompt",
            style_preset=style_preset,
            bounds_meters=[w, d],
            rooms=rooms,
            walls=walls,
            doors=doors,
            windows=windows,
            parser_backend="local_spatial_solver",
            notes=["Generated 2-bedroom apartment layout from natural-language prompt."],
        )

    def build_3bhk_apartment_scene(
        self,
        *,
        title: str = "3-Bedroom Modern Apartment (Sample Floor Plan)",
        style_preset: str = "modern_warm",
        source_type: str = "preset",
    ) -> SceneGraph:
        """Calibrated architectural SceneGraph matching the uploaded 3-bedroom sample plan."""
        w, d = 13.0, 12.6
        rooms = [
            RoomNode(
                id="room_balcony",
                name="Balcony",
                room_type="balcony",
                polygon=_rect_poly(0.0, 0.0, 4.4, 2.2),
                center=Point2D(x=2.2, y=1.1),
                area_sqm=9.68,
                floor_material="stone_paver",
                ceiling_height=2.85,
                color_hint=ROOM_COLORS["balcony"],
            ),
            RoomNode(
                id="room_dining",
                name="Dining Area",
                room_type="dining_area",
                polygon=_rect_poly(4.4, 0.0, 8.2, 3.8),
                center=Point2D(x=6.3, y=1.9),
                area_sqm=14.44,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["dining_area"],
            ),
            RoomNode(
                id="room_living",
                name="Living Room",
                room_type="living_room",
                polygon=_rect_poly(0.0, 2.2, 4.4, 8.2),
                center=Point2D(x=2.2, y=5.2),
                area_sqm=26.4,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["living_room"],
            ),
            RoomNode(
                id="room_kitchen",
                name="Kitchen",
                room_type="kitchen",
                polygon=_rect_poly(4.4, 3.8, 8.2, 8.2),
                center=Point2D(x=6.3, y=6.0),
                area_sqm=16.72,
                floor_material="travertine_tile",
                color_hint=ROOM_COLORS["kitchen"],
            ),
            RoomNode(
                id="room_primary_bed",
                name="Primary Bedroom",
                room_type="primary_bedroom",
                polygon=_rect_poly(8.2, 0.0, w, 5.2),
                center=Point2D(x=10.6, y=2.6),
                area_sqm=24.96,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["primary_bedroom"],
            ),
            RoomNode(
                id="room_primary_bath",
                name="Primary Bath",
                room_type="bathroom",
                polygon=_rect_poly(9.2, 5.2, w, 8.2),
                center=Point2D(x=11.1, y=6.7),
                area_sqm=11.4,
                floor_material="ceramic_tile",
                color_hint=ROOM_COLORS["bathroom"],
            ),
            RoomNode(
                id="room_bed_sw",
                name="Bedroom (West)",
                room_type="bedroom",
                polygon=_rect_poly(0.0, 8.2, 4.2, d),
                center=Point2D(x=2.1, y=10.4),
                area_sqm=18.48,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["bedroom"],
            ),
            RoomNode(
                id="room_entry",
                name="Entry",
                room_type="entry",
                polygon=_rect_poly(4.2, 8.2, 6.0, d),
                center=Point2D(x=5.1, y=10.4),
                area_sqm=7.92,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["entry"],
            ),
            RoomNode(
                id="room_hall_bath",
                name="Hall Bath",
                room_type="bathroom",
                polygon=_rect_poly(6.0, 8.2, 8.2, d),
                center=Point2D(x=7.1, y=10.4),
                area_sqm=9.68,
                floor_material="ceramic_tile",
                color_hint=ROOM_COLORS["bathroom"],
            ),
            RoomNode(
                id="room_bed_se",
                name="Bedroom (East)",
                room_type="bedroom",
                polygon=_rect_poly(8.2, 8.2, w, d),
                center=Point2D(x=10.6, y=10.4),
                area_sqm=21.12,
                floor_material="oak_hardwood",
                color_hint=ROOM_COLORS["bedroom"],
            ),
        ]

        walls = [
            # Outer perimeter
            WallSegment(id="w_top_balc", start=Point2D(x=0.0, y=0.0), end=Point2D(x=4.4, y=0.0), height=1.1, is_exterior=True, material="glass_railing"),
            WallSegment(id="w_top_mid", start=Point2D(x=4.4, y=0.0), end=Point2D(x=8.2, y=0.0), is_exterior=True),
            WallSegment(id="w_top_east", start=Point2D(x=8.2, y=0.0), end=Point2D(x=w, y=0.0), is_exterior=True),
            WallSegment(id="w_east", start=Point2D(x=w, y=0.0), end=Point2D(x=w, y=d), is_exterior=True),
            WallSegment(id="w_south", start=Point2D(x=0.0, y=d), end=Point2D(x=w, y=d), is_exterior=True),
            WallSegment(id="w_west_balc", start=Point2D(x=0.0, y=0.0), end=Point2D(x=0.0, y=2.2), height=1.1, is_exterior=True, material="glass_railing"),
            WallSegment(id="w_west_main", start=Point2D(x=0.0, y=2.2), end=Point2D(x=0.0, y=d), is_exterior=True),
            # Interior partitions
            WallSegment(id="w_balc_south", start=Point2D(x=0.0, y=2.2), end=Point2D(x=4.4, y=2.2)),
            WallSegment(id="w_balc_east", start=Point2D(x=4.4, y=0.0), end=Point2D(x=4.4, y=2.2)),
            WallSegment(id="w_east_wing", start=Point2D(x=8.2, y=0.0), end=Point2D(x=8.2, y=5.2)),
            WallSegment(id="w_pbed_south", start=Point2D(x=9.2, y=5.2), end=Point2D(x=w, y=5.2)),
            WallSegment(id="w_pbath_west", start=Point2D(x=9.2, y=5.2), end=Point2D(x=9.2, y=8.2)),
            WallSegment(id="w_pbath_south", start=Point2D(x=8.2, y=8.2), end=Point2D(x=w, y=8.2)),
            WallSegment(id="w_south_wing_top_w", start=Point2D(x=0.0, y=8.2), end=Point2D(x=4.2, y=8.2)),
            WallSegment(id="w_south_wing_top_b", start=Point2D(x=6.0, y=8.2), end=Point2D(x=8.2, y=8.2)),
            WallSegment(id="w_bed_sw_east", start=Point2D(x=4.2, y=8.2), end=Point2D(x=4.2, y=d)),
            WallSegment(id="w_entry_east", start=Point2D(x=6.0, y=8.2), end=Point2D(x=6.0, y=d)),
            WallSegment(id="w_hbath_east", start=Point2D(x=8.2, y=8.2), end=Point2D(x=8.2, y=d)),
        ]

        doors = [
            DoorOpening(id="d_balc", wall_id="w_balc_east", center=Point2D(x=4.4, y=1.3), width=0.92),
            DoorOpening(id="d_pbed", wall_id="w_east_wing", center=Point2D(x=8.2, y=4.4), width=0.92),
            DoorOpening(id="d_pbath", wall_id="w_pbath_west", center=Point2D(x=9.2, y=6.2), width=0.85),
            DoorOpening(id="d_bed_sw", wall_id="w_south_wing_top_w", center=Point2D(x=3.4, y=8.2), width=0.90),
            DoorOpening(id="d_entry", wall_id="w_south", center=Point2D(x=5.1, y=d), width=1.0),
            DoorOpening(id="d_hbath", wall_id="w_entry_east", center=Point2D(x=6.0, y=9.4), width=0.82),
            DoorOpening(id="d_bed_se", wall_id="w_pbath_south", center=Point2D(x=9.1, y=8.2), width=0.90),
        ]

        windows = [
            WindowOpening(id="win_balc", wall_id="w_balc_south", center=Point2D(x=2.2, y=2.2), width=2.0),
            WindowOpening(id="win_dining", wall_id="w_top_mid", center=Point2D(x=6.3, y=0.0), width=2.2),
            WindowOpening(id="win_pbed_n", wall_id="w_top_east", center=Point2D(x=10.6, y=0.0), width=2.0),
            WindowOpening(id="win_pbed_e", wall_id="w_east", center=Point2D(x=w, y=2.6), width=1.8),
            WindowOpening(id="win_living", wall_id="w_west_main", center=Point2D(x=0.0, y=5.2), width=2.2),
            WindowOpening(id="win_bed_sw", wall_id="w_west_main", center=Point2D(x=0.0, y=10.4), width=1.6),
            WindowOpening(id="win_bed_se", wall_id="w_south", center=Point2D(x=10.8, y=d), width=1.8),
        ]

        return SceneGraph(
            scene_id=f"scene_{uuid.uuid4().hex[:8]}",
            title=title,
            source_type=source_type,  # type: ignore[arg-type]
            style_preset=style_preset,
            bounds_meters=[w, d],
            rooms=rooms,
            walls=walls,
            doors=doors,
            windows=windows,
            parser_backend="calibrated_sample_blueprint",
            notes=[
                "Calibrated 3-bedroom apartment layout matching the uploaded reference plan.",
                "Includes balcony, open dining/kitchen island, living room, primary suite, and hall bath.",
            ],
        )

    def _finalize_scene_graph(self, sg: SceneGraph) -> SceneGraph:
        """Normalize room bounds, populate intelligent furniture if missing, and place lights."""
        if not sg.furniture:
            sg.furniture = self._populate_all_furniture(sg)
        if not sg.lights:
            sg.lights = self._generate_lights(sg)
        if not sg.placement_rules:
            sg.placement_rules = [
                "Maintain >= 0.85m clearance around door swings.",
                "Anchor beds and TV consoles flush to structural walls.",
                "Center dining tables and rugs within room circulation zones.",
                "Align kitchen islands parallel to primary counter walls with 1.05m walkway.",
            ]
        return sg

    def _populate_all_furniture(self, sg: SceneGraph) -> list[FurnitureItem]:
        items: list[FurnitureItem] = []
        for room in sg.rooms:
            items.extend(self.populate_furniture_for_room(room, sg.doors))
        return items

    def fit_furniture_to_rooms(self, sg: SceneGraph) -> None:
        """Keep furniture footprints inside their room polygons and avoid overlaps."""
        from shapely.affinity import rotate, translate
        from shapely.geometry import Point, Polygon, box

        fitted: list[FurnitureItem] = []
        by_room: dict[str, list[FurnitureItem]] = {}
        for item in sg.furniture:
            by_room.setdefault(item.room_id, []).append(item)

        for room in sg.rooms:
            room_items = by_room.get(room.id, [])
            if not room_items:
                continue
            shape = Polygon([(point.x, point.y) for point in room.polygon])
            if not shape.is_valid:
                shape = shape.buffer(0)
            if shape.geom_type == "MultiPolygon":
                shape = max(shape.geoms, key=lambda item: item.area)
            if shape.is_empty or shape.area < 0.5:
                continue
            usable = shape.buffer(-0.025)
            if usable.is_empty:
                usable = shape
            min_x, min_z, max_x, max_z = usable.bounds
            occupied = []
            # Large objects claim space first; rugs are allowed under furniture.
            ordered = sorted(room_items, key=lambda item: (item.category == "rug", -(item.size[0] * item.size[2])))
            for item in ordered:
                width = max(0.05, float(item.size[0]))
                depth = max(0.05, float(item.size[2]))
                angle = -float(item.rotation_y_deg or 0.0)
                base = rotate(box(-width * 0.5, -depth * 0.5, width * 0.5, depth * 0.5), angle, origin=(0, 0))
                origin_x, origin_z = float(item.position[0]), float(item.position[2])

                def footprint_at(x: float, z: float):
                    return translate(base, xoff=x, yoff=z)

                candidates = [(origin_x, origin_z)]
                step = max(0.25, min(width, depth, 0.5))
                x_values = np.arange(min_x + min(width, 0.5) * 0.5, max_x, step)
                z_values = np.arange(min_z + min(depth, 0.5) * 0.5, max_z, step)
                candidates.extend((float(x), float(z)) for x in x_values for z in z_values)
                room_center = usable.representative_point()
                candidates.append((room_center.x, room_center.y))
                candidates.sort(key=lambda point: (point[0] - origin_x) ** 2 + (point[1] - origin_z) ** 2)

                placement = None
                for x, z in candidates:
                    footprint = footprint_at(x, z)
                    if not usable.covers(footprint):
                        continue
                    if item.category != "rug" and any(footprint.intersects(other) for other in occupied):
                        continue
                    placement = (x, z, footprint)
                    break
                if placement is None:
                    continue
                item.position[0] = round(placement[0], 3)
                item.position[2] = round(placement[1], 3)
                fitted.append(item)
                if item.category != "rug":
                    occupied.append(placement[2])

        # Preserve items whose room was not represented by a polygon.
        known_ids = {room.id for room in sg.rooms}
        fitted.extend(item for item in sg.furniture if item.room_id not in known_ids)
        sg.furniture = fitted

    def populate_furniture_for_room(
        self,
        room: RoomNode,
        doors: list[DoorOpening],
    ) -> list[FurnitureItem]:
        """Intelligent spatial furniture placement respecting room bounds and door clearances."""
        xs = [p.x for p in room.polygon]
        ys = [p.y for p in room.polygon]
        if not xs or not ys:
            return []
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        rw = max(x1 - x0, 1.2)
        rh = max(y1 - y0, 1.2)
        cx = (x0 + x1) * 0.5
        cy = (y0 + y1) * 0.5
        rid = room.id
        rtype = room.room_type
        placed: list[FurnitureItem] = []

        if rtype in {"living_room", "drawing_room", "double_height", "lobby"}:
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_rug",
                    name="Woven Area Rug",
                    category="rug",
                    room_id=rid,
                    position=[cx + 0.15, 0.0, cy],
                    size=[min(rw * 0.65, 2.8), 0.02, min(rh * 0.55, 3.2)],
                    material="fabric_rug",
                ),
                FurnitureItem(
                    id=f"{rid}_sofa",
                    name="3-Seater Sofa",
                    category="sofa",
                    room_id=rid,
                    position=[min(x1 - 0.55, cx + 1.05), 0.0, cy + 0.1],
                    size=[0.92, 0.82, min(2.3, rh * 0.45)],
                    rotation_y_deg=90.0,
                    material="fabric_linen",
                ),
                FurnitureItem(
                    id=f"{rid}_loveseat",
                    name="Loveseat",
                    category="loveseat",
                    room_id=rid,
                    position=[cx - 0.1, 0.0, max(y0 + 0.65, cy - 1.35)],
                    size=[min(1.65, rw * 0.42), 0.82, 0.88],
                    rotation_y_deg=0.0,
                    material="fabric_linen",
                ),
                FurnitureItem(
                    id=f"{rid}_coffee",
                    name="Oak Coffee Table",
                    category="coffee_table",
                    room_id=rid,
                    position=[cx, 0.0, cy + 0.1],
                    size=[0.72, 0.42, 1.15],
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_tv_console",
                    name="Media Console & TV",
                    category="tv_console",
                    room_id=rid,
                    position=[x0 + 0.34, 0.0, cy],
                    size=[0.44, 0.55, min(1.8, rh * 0.38)],
                    rotation_y_deg=90.0,
                    material="wood_walnut",
                ),
                FurnitureItem(
                    id=f"{rid}_lamp",
                    name="Floor Lamp",
                    category="lamp",
                    room_id=rid,
                    position=[x0 + 0.45, 0.0, y1 - 0.55],
                    size=[0.38, 1.62, 0.38],
                    material="brushed_brass",
                ),
            ])
        elif rtype == "dining_area":
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_table",
                    name="Dining Table",
                    category="dining_table",
                    room_id=rid,
                    position=[cx, 0.0, cy],
                    size=[min(1.15, rw * 0.42), 0.76, min(1.85, rh * 0.55)],
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_chair_1",
                    name="Dining Chair W1",
                    category="dining_chair",
                    room_id=rid,
                    position=[cx - 0.72, 0.0, cy - 0.42],
                    size=[0.48, 0.86, 0.48],
                    rotation_y_deg=90.0,
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_chair_2",
                    name="Dining Chair W2",
                    category="dining_chair",
                    room_id=rid,
                    position=[cx - 0.72, 0.0, cy + 0.42],
                    size=[0.48, 0.86, 0.48],
                    rotation_y_deg=90.0,
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_chair_3",
                    name="Dining Chair E1",
                    category="dining_chair",
                    room_id=rid,
                    position=[cx + 0.72, 0.0, cy - 0.42],
                    size=[0.48, 0.86, 0.48],
                    rotation_y_deg=-90.0,
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_chair_4",
                    name="Dining Chair E2",
                    category="dining_chair",
                    room_id=rid,
                    position=[cx + 0.72, 0.0, cy + 0.42],
                    size=[0.48, 0.86, 0.48],
                    rotation_y_deg=-90.0,
                    material="wood_oak",
                ),
            ])
        elif rtype == "kitchen":
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_island",
                    name="Kitchen Island & Sink",
                    category="kitchen_island",
                    room_id=rid,
                    position=[cx - 0.35, 0.0, cy],
                    size=[0.95, 0.92, min(2.2, rh * 0.56)],
                    material="marble_quartz",
                ),
                FurnitureItem(
                    id=f"{rid}_counter",
                    name="Kitchen Counter & Range",
                    category="kitchen_counter",
                    room_id=rid,
                    position=[x1 - 0.36, 0.0, cy],
                    size=[0.65, 0.92, min(2.6, rh * 0.68)],
                    material="marble_quartz",
                ),
                FurnitureItem(
                    id=f"{rid}_fridge",
                    name="Refrigerator",
                    category="fridge",
                    room_id=rid,
                    position=[x1 - 0.40, 0.0, y1 - 0.55],
                    size=[0.74, 1.95, 0.76],
                    material="brushed_steel",
                ),
                FurnitureItem(
                    id=f"{rid}_stool_1",
                    name="Barstool 1",
                    category="barstool",
                    room_id=rid,
                    position=[cx - 1.05, 0.0, cy - 0.55],
                    size=[0.40, 0.72, 0.40],
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_stool_2",
                    name="Barstool 2",
                    category="barstool",
                    room_id=rid,
                    position=[cx - 1.05, 0.0, cy + 0.55],
                    size=[0.40, 0.72, 0.40],
                    material="wood_oak",
                ),
            ])
        elif rtype in {"primary_bedroom", "bedroom"}:
            is_primary = rtype == "primary_bedroom"
            bed_w = 1.92 if is_primary else 1.62
            bed_d = 2.08
            # Anchor headboard against right wall if room is east-aligned, else bottom/top
            east_side = x1 > 7.5
            if east_side:
                bed_pos = [x1 - bed_d * 0.5 - 0.14, 0.0, cy]
                rot = -90.0
                ns1 = [x1 - 0.32, 0.0, cy - bed_w * 0.5 - 0.32]
                ns2 = [x1 - 0.32, 0.0, cy + bed_w * 0.5 + 0.32]
                dresser = [x0 + 0.34, 0.0, cy]
            else:
                bed_pos = [cx, 0.0, y1 - bed_d * 0.5 - 0.14]
                rot = 180.0
                ns1 = [cx - bed_w * 0.5 - 0.32, 0.0, y1 - 0.32]
                ns2 = [cx + bed_w * 0.5 + 0.32, 0.0, y1 - 0.32]
                dresser = [x0 + 0.34, 0.0, cy - 0.2]

            placed.extend([
                FurnitureItem(
                    id=f"{rid}_bed",
                    name="King Bed" if is_primary else "Queen Bed",
                    category="bed_king" if is_primary else "bed_queen",
                    room_id=rid,
                    position=bed_pos,
                    size=[bed_w, 1.05, bed_d],
                    rotation_y_deg=rot,
                    material="fabric_linen",
                ),
                FurnitureItem(
                    id=f"{rid}_ns1",
                    name="Nightstand L",
                    category="nightstand",
                    room_id=rid,
                    position=ns1,
                    size=[0.50, 0.54, 0.45],
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_ns2",
                    name="Nightstand R",
                    category="nightstand",
                    room_id=rid,
                    position=ns2,
                    size=[0.50, 0.54, 0.45],
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_dresser",
                    name="Dresser",
                    category="dresser",
                    room_id=rid,
                    position=dresser,
                    size=[0.48, 0.88, 1.25],
                    material="wood_oak",
                ),
            ])
        elif rtype == "bathroom":
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_vanity",
                    name="Vanity Sink",
                    category="vanity_sink",
                    room_id=rid,
                    position=[cx, 0.0, y0 + 0.34],
                    size=[min(1.35, rw * 0.62), 0.86, 0.52],
                    material="marble_quartz",
                ),
                FurnitureItem(
                    id=f"{rid}_toilet",
                    name="Toilet",
                    category="toilet",
                    room_id=rid,
                    position=[x1 - 0.42, 0.0, cy + 0.15],
                    size=[0.45, 0.76, 0.68],
                    rotation_y_deg=-90.0,
                    material="ceramic_white",
                ),
                FurnitureItem(
                    id=f"{rid}_shower",
                    name="Walk-in Shower / Tub",
                    category="bathtub" if rh > 3.2 else "shower",
                    room_id=rid,
                    position=[cx, 0.0, y1 - 0.52],
                    size=[min(1.45, rw * 0.72), 0.55 if rh > 3.2 else 2.05, 0.86],
                    material="ceramic_white",
                ),
            ])
        elif rtype in {"balcony", "terrace", "porch"}:
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_lounge1",
                    name="Outdoor Lounge Chair",
                    category="dining_chair",
                    room_id=rid,
                    position=[x0 + min(0.9, rw * 0.45), 0.0, cy],
                    size=[0.68, 0.80, 0.68],
                    rotation_y_deg=35.0,
                    material="wood_oak",
                ),
                FurnitureItem(
                    id=f"{rid}_plant",
                    name="Planter",
                    category="plant",
                    room_id=rid,
                    position=[x1 - min(0.55, rw * 0.35), 0.0, y0 + min(0.45, rh * 0.35)],
                    size=[0.42, 0.95, 0.42],
                    material="foliage_green",
                ),
            ])
        elif rtype == "staircase":
            placed.append(
                FurnitureItem(
                    id=f"{rid}_stairs",
                    name="Staircase (UP)",
                    category="staircase",
                    room_id=rid,
                    position=[cx, 0.0, cy],
                    size=[min(rw * 0.78, 2.2), 2.85, min(rh * 0.82, 3.2)],
                    material="wood_oak",
                )
            )
        elif rtype in {"dressing", "closet"}:
            placed.append(
                FurnitureItem(
                    id=f"{rid}_wardrobe",
                    name="Built-in Wardrobe",
                    category="dresser",
                    room_id=rid,
                    position=[cx, 0.0, y0 + 0.35],
                    size=[min(rw * 0.8, 1.8), 2.15, 0.58],
                    material="wood_walnut",
                )
            )
        elif rtype in {"wash_area", "store", "puja"}:
            placed.append(
                FurnitureItem(
                    id=f"{rid}_unit",
                    name="Washer / Utility Unit" if rtype == "wash_area" else ("Puja Altar" if rtype == "puja" else "Storage Shelving"),
                    category="dresser",
                    room_id=rid,
                    position=[cx, 0.0, cy],
                    size=[min(rw * 0.6, 0.85), 0.92 if rtype == "wash_area" else 1.5, min(rh * 0.6, 0.75)],
                    material="brushed_steel" if rtype == "wash_area" else "wood_oak",
                )
            )
        elif rtype == "study":
            placed.extend([
                FurnitureItem(
                    id=f"{rid}_desk",
                    name="Work Desk",
                    category="dining_table",
                    room_id=rid,
                    position=[cx, 0.0, y0 + 0.55],
                    size=[1.50, 0.75, 0.72],
                    material="wood_walnut",
                ),
                FurnitureItem(
                    id=f"{rid}_chair",
                    name="Task Chair",
                    category="dining_chair",
                    room_id=rid,
                    position=[cx, 0.0, y0 + 1.20],
                    size=[0.54, 0.92, 0.54],
                    rotation_y_deg=180.0,
                    material="fabric_linen",
                ),
            ])
        elif rtype == "entry":
            placed.append(
                FurnitureItem(
                    id=f"{rid}_console",
                    name="Entry Console",
                    category="dresser",
                    room_id=rid,
                    position=[x0 + 0.30, 0.0, cy],
                    size=[0.38, 0.82, 1.0],
                    material="wood_oak",
                )
            )

        return self._resolve_door_clearances(placed, doors)

    def _resolve_door_clearances(
        self,
        items: list[FurnitureItem],
        doors: list[DoorOpening],
    ) -> list[FurnitureItem]:
        """Nudge or prune non-rug furniture colliding with door swing zones."""
        filtered: list[FurnitureItem] = []
        for item in items:
            if item.category == "rug":
                filtered.append(item)
                continue
            ix, iz = item.position[0], item.position[2]
            blocked = False
            for d in doors:
                if math.hypot(ix - d.center.x, iz - d.center.y) < 0.65:
                    blocked = True
                    break
            if not blocked:
                filtered.append(item)
        return filtered

    def _generate_lights(self, sg: SceneGraph) -> list[LightNode]:
        lights: list[LightNode] = []
        for idx, r in enumerate(sg.rooms):
            lights.append(
                LightNode(
                    id=f"light_{idx + 1}",
                    room_id=r.id,
                    light_type="point",
                    position=[r.center.x, max(2.2, r.ceiling_height - 0.25), r.center.y],
                    color="#fff4e0" if r.room_type != "bathroom" else "#f4faff",
                    intensity=1.4 if r.area_sqm > 14 else 1.0,
                )
            )
        return lights
