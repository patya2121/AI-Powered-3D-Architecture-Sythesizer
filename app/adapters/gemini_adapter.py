from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from google import genai
from google.genai import types

from app.config import Settings
from app.schemas.scene_graph import SceneGraph
from .base import VisionSceneAdapter

ARCHITECTURAL_SYSTEM_INSTRUCTION = """You are an expert 3D architectural layout parser and spatial computing planner.
Given a 2D architectural floor plan image (or a natural-language description) plus optional CV bounding hints:
1. Extract accurate real-world dimensions in meters (origin at top-left [0, 0], X right, Y down in 2D plan).
2. Identify every room with a tight polygon, room_type (living_room, primary_bedroom, bedroom, bathroom, kitchen, dining_area, balcony, entry, hallway, closet), center, area_sqm, and floor_material.
3. Produce orthogonal, connected WallSegment entries enclosing rooms and partitions (avoid floating walls).
4. Place DoorOpening and WindowOpening items referencing valid wall_id values.
5. Populate realistic, non-overlapping FurnitureItem entries inside each room using Y-up 3D coordinates where 3D X = 2D X, 3D Z = 2D Y, and 3D Y = height above floor (0.0 for floor-standing items).
6. Add warm/neutral LightNode points per room.
Return strictly valid JSON matching the SceneGraph schema."""


class GeminiSceneAdapter(VisionSceneAdapter):
    """Google Gemini API adapter using google-genai Interactions API."""

    provider_id = "gemini"
    display_name = "Google Gemini"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.gemini_api_key.strip())

    def _client(self) -> genai.Client:
        return genai.Client(
            api_key=self.settings.gemini_api_key.strip(),
            http_options=types.HttpOptions(
                timeout=10_000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def parse_floorplan(
        self,
        image_bytes: bytes,
        mime_type: str,
        style_preset: str,
        cv_hints: dict[str, Any] | None = None,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("GEMINI_API_KEY is not configured")

        client = self._client()
        hints_text = json.dumps(cv_hints or {}, indent=2)
        prompt = (
            f"Analyze this 2D architectural floor plan and convert it into a complete 3D SceneGraph.\n"
            f"Style preset: {style_preset}.\n"
            f"CV pre-analysis hints (pixel dimensions & detected bounds): {hints_text}\n"
            f"Ensure all rooms, walls, doors, windows, and furniture fit coherently in meters."
        )
        b64 = base64.b64encode(image_bytes).decode("utf-8")

        interaction = client.interactions.create(
            model=self.settings.gemini_model,
            system_instruction=ARCHITECTURAL_SYSTEM_INSTRUCTION,
            input=[
                {"type": "text", "text": prompt},
                {"type": "image", "data": b64, "mime_type": mime_type},
            ],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": SceneGraph.model_json_schema(),
            },
        )
        sg = SceneGraph.model_validate_json(interaction.output_text)
        if not sg.scene_id:
            sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
        sg.parser_backend = f"gemini:{self.settings.gemini_model}"
        sg.style_preset = style_preset
        return sg

    def parse_text_prompt(
        self,
        prompt: str,
        style_preset: str,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("GEMINI_API_KEY is not configured")

        client = self._client()
        full_prompt = (
            f"Design a complete, physically plausible 3D architectural SceneGraph for this request:\n"
            f"Prompt: {prompt}\n"
            f"Style preset: {style_preset}\n"
            f"Make rooms contiguous with shared walls, doorways connecting adjacent spaces, windows on exterior walls, "
            f"and realistic non-overlapping furniture."
        )

        interaction = client.interactions.create(
            model=self.settings.gemini_model,
            system_instruction=ARCHITECTURAL_SYSTEM_INSTRUCTION,
            input=full_prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": SceneGraph.model_json_schema(),
            },
        )
        sg = SceneGraph.model_validate_json(interaction.output_text)
        if not sg.scene_id:
            sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
        sg.parser_backend = f"gemini:{self.settings.gemini_model}"
        sg.source_type = "text_prompt"
        sg.style_preset = style_preset
        return sg
