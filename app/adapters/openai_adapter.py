from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from openai import OpenAI

from app.config import Settings
from app.schemas.scene_graph import SceneGraph
from .base import VisionSceneAdapter
from .gemini_adapter import ARCHITECTURAL_SYSTEM_INSTRUCTION


class OpenAISceneAdapter(VisionSceneAdapter):
    """OpenAI Vision & structured JSON adapter."""

    provider_id = "openai"
    display_name = "OpenAI"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.openai_api_key.strip())

    def _client(self) -> OpenAI:
        return OpenAI(api_key=self.settings.openai_api_key.strip(), timeout=10.0, max_retries=0)

    def parse_floorplan(
        self,
        image_bytes: bytes,
        mime_type: str,
        style_preset: str,
        cv_hints: dict[str, Any] | None = None,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("OPENAI_API_KEY is not configured")

        client = self._client()
        b64 = base64.b64encode(image_bytes).decode("utf-8")
        schema_str = json.dumps(SceneGraph.model_json_schema())
        hints_str = json.dumps(cv_hints or {})

        response = client.chat.completions.create(
            model=self.settings.openai_model,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": ARCHITECTURAL_SYSTEM_INSTRUCTION
                    + f"\nReturn ONLY JSON conforming to this JSON Schema: {schema_str}",
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Convert this floor plan into a 3D SceneGraph in meters. "
                                f"Style preset: {style_preset}. CV hints: {hints_str}"
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                        },
                    ],
                },
            ],
        )
        raw = response.choices[0].message.content or "{}"
        sg = SceneGraph.model_validate_json(raw)
        if not sg.scene_id:
            sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
        sg.parser_backend = f"openai:{self.settings.openai_model}"
        sg.style_preset = style_preset
        return sg

    def parse_text_prompt(
        self,
        prompt: str,
        style_preset: str,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("OPENAI_API_KEY is not configured")

        client = self._client()
        schema_str = json.dumps(SceneGraph.model_json_schema())
        response = client.chat.completions.create(
            model=self.settings.openai_model,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": ARCHITECTURAL_SYSTEM_INSTRUCTION
                    + f"\nReturn ONLY JSON conforming to this JSON Schema: {schema_str}",
                },
                {
                    "role": "user",
                    "content": f"Prompt: {prompt}\nStyle preset: {style_preset}",
                },
            ],
        )
        raw = response.choices[0].message.content or "{}"
        sg = SceneGraph.model_validate_json(raw)
        if not sg.scene_id:
            sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
        sg.parser_backend = f"openai:{self.settings.openai_model}"
        sg.source_type = "text_prompt"
        sg.style_preset = style_preset
        return sg
