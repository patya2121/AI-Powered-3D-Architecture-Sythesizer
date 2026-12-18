from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DefaultRoomSpec:
    width_m: float
    depth_m: float
    ceiling_height_m: float
    floor_material: str
    color_hint: str


ARCHITECTURAL_DEFAULTS: dict[str, float] = {
    "exterior_wall_thickness_m": 0.22,
    "interior_wall_thickness_m": 0.14,
    "half_wall_height_m": 1.10,
    "ceiling_height_m": 2.85,
    "double_height_ceiling_m": 5.60,
    "door_main_width_m": 1.20,
    "door_room_width_m": 0.90,
    "door_toilet_width_m": 0.75,
    "door_height_m": 2.10,
    "window_width_m": 1.20,
    "window_height_m": 1.20,
    "window_sill_m": 0.85,
    "vent_width_m": 0.60,
    "vent_height_m": 0.60,
    "vent_sill_m": 1.55,
    "default_building_span_m": 13.5,
}


DEFAULT_ROOM_SPECS: dict[str, DefaultRoomSpec] = {
    "living_room": DefaultRoomSpec(4.6, 5.2, 2.85, "oak_hardwood", "#e8dcc4"),
    "drawing_room": DefaultRoomSpec(4.5, 3.8, 2.85, "oak_hardwood", "#eadbc2"),
    "dining_area": DefaultRoomSpec(3.6, 3.8, 2.85, "oak_hardwood", "#ead7b7"),
    "kitchen": DefaultRoomSpec(3.4, 3.7, 2.85, "travertine_tile", "#e3d9c6"),
    "primary_bedroom": DefaultRoomSpec(4.5, 4.2, 2.85, "oak_hardwood", "#e5d5bc"),
    "bedroom": DefaultRoomSpec(3.6, 4.0, 2.85, "oak_hardwood", "#e8dac2"),
    "bathroom": DefaultRoomSpec(1.8, 2.4, 2.85, "ceramic_tile", "#cfe2ec"),
    "balcony": DefaultRoomSpec(3.6, 1.2, 1.10, "stone_paver", "#d5d8dc"),
    "terrace": DefaultRoomSpec(4.2, 3.8, 1.10, "stone_paver", "#d7dbdf"),
    "porch": DefaultRoomSpec(3.2, 2.6, 2.85, "stone_paver", "#d9dce0"),
    "carport": DefaultRoomSpec(3.2, 5.2, 2.85, "stone_paver", "#cfd4da"),
    "staircase": DefaultRoomSpec(2.8, 3.6, 2.85, "oak_hardwood", "#ded8ce"),
    "lobby": DefaultRoomSpec(3.4, 2.6, 2.85, "oak_hardwood", "#e5ddd0"),
    "entry": DefaultRoomSpec(2.0, 2.4, 2.85, "oak_hardwood", "#e6dbc9"),
    "passage": DefaultRoomSpec(1.5, 3.2, 2.85, "oak_hardwood", "#dfd6c7"),
    "hallway": DefaultRoomSpec(1.6, 3.2, 2.85, "oak_hardwood", "#dfd6c7"),
    "study": DefaultRoomSpec(2.8, 3.0, 2.85, "walnut_hardwood", "#dce2d8"),
    "puja": DefaultRoomSpec(1.6, 1.8, 2.85, "marble_quartz", "#f1e8d6"),
    "store": DefaultRoomSpec(1.5, 1.8, 2.85, "travertine_tile", "#ddd6c9"),
    "wash_area": DefaultRoomSpec(1.5, 2.0, 2.85, "ceramic_tile", "#d4e3ea"),
    "dressing": DefaultRoomSpec(2.2, 1.8, 2.85, "oak_hardwood", "#dfd1bc"),
    "closet": DefaultRoomSpec(1.6, 1.5, 2.85, "oak_hardwood", "#d4c3aa"),
    "double_height": DefaultRoomSpec(4.5, 4.0, 5.60, "oak_hardwood", "#e6dfc9"),
}


ABBREVIATION_MAP: dict[str, str] = {
    # Bedrooms
    "br": "bedroom",
    "bed": "bedroom",
    "bedroom": "bedroom",
    "mbr": "primary_bedroom",
    "m.bed": "primary_bedroom",
    "m.bed room": "primary_bedroom",
    "master": "primary_bedroom",
    "primary": "primary_bedroom",
    # Bathrooms / Toilets
    "bh": "bathroom",
    "ba": "bathroom",
    "bath": "bathroom",
    "bathroom": "bathroom",
    "wc": "bathroom",
    "c.r": "bathroom",
    "c.r.": "bathroom",
    "cr": "bathroom",
    "toilet": "bathroom",
    "toil": "bathroom",
    "powder": "bathroom",
    # Living / Drawing / Dining / Kitchen
    "lr": "living_room",
    "living": "living_room",
    "lounge": "living_room",
    "drawing": "drawing_room",
    "drg": "drawing_room",
    "dr": "dining_area",
    "dining": "dining_area",
    "kit": "kitchen",
    "kitchen": "kitchen",
    "pantry": "store",
    "store": "store",
    # Utility / Puja / Study / Dressing
    "wash": "wash_area",
    "utility": "wash_area",
    "laundry": "wash_area",
    "puja": "puja",
    "pooja": "puja",
    "study": "study",
    "office": "study",
    "dress": "dressing",
    "wic": "dressing",
    "wardrobe": "closet",
    "cl": "closet",
    "closet": "closet",
    # Circulation / Exterior
    "balc": "balcony",
    "balcony": "balcony",
    "terrace": "terrace",
    "open terrace": "terrace",
    "covered terrace": "terrace",
    "porch": "porch",
    "carport": "carport",
    "garage": "carport",
    "lobby": "lobby",
    "foyer": "entry",
    "entry": "entry",
    "passage": "passage",
    "hall": "hallway",
    "stair": "staircase",
    "stairs": "staircase",
    "up": "staircase",
    "dn": "staircase",
    "double height": "double_height",
}


APPLIANCE_ABBREVIATIONS: dict[str, str] = {
    "REF": "Refrigerator",
    "DW": "Dishwasher",
    "W/D": "Washer & Dryer",
    "W": "Washing Machine",
    "D": "Dryer",
    "DR": "Dryer / Dining Room",
    "WH": "Water Heater",
    "AC": "Air Conditioning",
    "A/C": "Air Conditioning",
    "GFCI": "GFCI Wet-Zone Outlet",
    "AFF": "Above Finished Floor",
    "CLG": "Ceiling Height",
    "NIC": "Not in Contract",
}


SYMBOL_LEGEND: list[dict[str, str]] = [
    {"symbol": "Thick Solid / Parallel Lines", "meaning": "Exterior / Load-bearing Wall (default 0.22 m)", "category": "Structural"},
    {"symbol": "Thin Parallel Lines", "meaning": "Interior Partition Wall (default 0.14 m)", "category": "Structural"},
    {"symbol": "Dashed / Dotted Wall", "meaning": "Half-wall, Ledge, or Double-height Opening", "category": "Structural"},
    {"symbol": "Wall Break + Quarter-Circle Arc", "meaning": "Single Hinged Door (default 0.90 × 2.10 m)", "category": "Openings"},
    {"symbol": "Overlapping Parallel Lines in Gap", "meaning": "Sliding / Pocket Door", "category": "Openings"},
    {"symbol": "Thin Multi-Line Glass Bar", "meaning": "Window (default 1.20 × 1.20 m, sill 0.85 m)", "category": "Openings"},
    {"symbol": "Parallel Treads + UP / DN Arrow", "meaning": "Straight or Spiral Staircase", "category": "Circulation"},
    {"symbol": "D1 / D2 / D3 & W1..W9 Marks", "meaning": "Door & Window Schedule Identifiers", "category": "Schedules"},
    {"symbol": "Crosshair Circle / $ / GFCI", "meaning": "Ceiling Light, Dimmer Switch, Wet-Zone Outlet", "category": "MEP / Electrical"},
    {"symbol": "BR, MBR, C.R., KIT, REF, W/D", "meaning": "Bedroom, Master Bed, Comfort Room, Kitchen, Fridge, Laundry", "category": "Abbreviations"},
]


def classify_architectural_label(label: str) -> str:
    """Resolve a floor plan label or abbreviation into a canonical room_type."""
    low = re.sub(r"[^a-z0-9.\s]", " ", label.lower()).strip()
    if not low:
        return "living_room"
    for key, rtype in ABBREVIATION_MAP.items():
        if re.search(rf"(^|\s){re.escape(key)}(\s|$)", low):
            return rtype
    if "bed" in low:
        return "primary_bedroom" if ("primary" in low or "master" in low or "m." in low) else "bedroom"
    if "bath" in low or "toilet" in low or "c.r" in low:
        return "bathroom"
    if "terrace" in low:
        return "terrace"
    if "balcon" in low:
        return "balcony"
    if "stair" in low:
        return "staircase"
    return "living_room"


def parse_dimension_to_meters(text: str) -> float | None:
    """Parse imperial (14'-2\", 12', 36\") or metric (4.40M, 3.50) dimension text into meters."""
    s = text.strip()
    # Feet + inches: e.g. 14'-2" or 14' 2"
    m_fi = re.search(r"(\d+(?:\.\d+)?)\s*['’]\s*[- ]?\s*(\d+(?:\.\d+)?)\s*[\"”]?", s)
    if m_fi:
        feet = float(m_fi.group(1))
        inches = float(m_fi.group(2))
        return round((feet + inches / 12.0) * 0.3048, 3)

    # Feet only: e.g. 12'
    m_ft = re.search(r"(\d+(?:\.\d+)?)\s*['’]", s)
    if m_ft:
        return round(float(m_ft.group(1)) * 0.3048, 3)

    # Metric: e.g. 12.00M or 4.40
    m_m = re.search(r"(\d+(?:\.\d+)?)\s*[mM]?\b", s)
    if m_m:
        val = float(m_m.group(1))
        if 0.4 <= val <= 60.0:
            return round(val, 3)
    return None
