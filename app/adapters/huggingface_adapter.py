from __future__ import annotations

import base64
import io
import json
import re
import uuid
from typing import Any

from huggingface_hub import InferenceClient

from app.config import Settings
from app.schemas.scene_graph import SceneGraph
from .base import DepthAdapter, TextureAdapter, VisionSceneAdapter
from .gemini_adapter import ARCHITECTURAL_SYSTEM_INSTRUCTION


def _extract_json_payload(raw_text: str) -> str:
    """Strip markdown fences or surrounding prose to isolate a JSON object."""
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if fence:
        return fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


class HuggingFaceSceneAdapter(VisionSceneAdapter):
    """Hugging Face free/open-weights VLM & LLM adapter via InferenceClient."""

    provider_id = "huggingface"
    display_name = "Hugging Face (Open LLM/VLM)"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.hf_token.strip())

    def _client(self) -> InferenceClient:
        return InferenceClient(token=self.settings.hf_token.strip(), timeout=15.0)

    def _vlm_candidates(self) -> list[str]:
        models = [
            self.settings.hf_vlm_model,
            "Qwen/Qwen3-VL-8B-Instruct",
            "google/gemma-4-26B-A4B-it",
            "google/gemma-3-4b-it",
        ]
        return list(dict.fromkeys(m for m in models if m))

    def _llm_candidates(self) -> list[str]:
        models = [
            self.settings.hf_llm_model,
            "Qwen/Qwen3.5-9B",
            "google/gemma-4-26B-A4B-it",
            "meta-llama/Llama-3.1-8B-Instruct",
        ]
        return list(dict.fromkeys(m for m in models if m))

    def parse_floorplan(
        self,
        image_bytes: bytes,
        mime_type: str,
        style_preset: str,
        cv_hints: dict[str, Any] | None = None,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("HF_TOKEN is not configured")

        client = self._client()
        b64 = base64.b64encode(image_bytes).decode("utf-8")
        schema_str = json.dumps(SceneGraph.model_json_schema())
        hints_str = json.dumps(cv_hints or {})
        user_prompt = (
            f"Analyze this 2D architectural floor plan and output ONLY valid JSON matching this SceneGraph schema:\n"
            f"{schema_str}\n\n"
            f"Style preset: {style_preset}\n"
            f"CV pre-analysis hints (pixel & meter bounds): {hints_str}\n"
            f"Return strictly JSON with no markdown commentary."
        )

        last_exc: Exception | None = None
        for model_id in self._vlm_candidates():
            try:
                resp = client.chat_completion(
                    model=model_id,
                    messages=[
                        {"role": "system", "content": ARCHITECTURAL_SYSTEM_INSTRUCTION},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": user_prompt},
                                {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                            ],
                        },
                    ],
                    max_tokens=2600,
                    temperature=0.1,
                )
                raw = resp.choices[0].message.content or "{}"
                sg = SceneGraph.model_validate_json(_extract_json_payload(raw))
                if not sg.scene_id:
                    sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
                sg.parser_backend = f"huggingface:{model_id}"
                sg.style_preset = style_preset
                return sg
            except Exception as exc:
                last_exc = exc

        raise RuntimeError(f"Hugging Face VLM models unavailable: {last_exc}")

    def parse_text_prompt(
        self,
        prompt: str,
        style_preset: str,
    ) -> SceneGraph:
        if not self.is_configured():
            raise RuntimeError("HF_TOKEN is not configured")

        client = self._client()
        schema_str = json.dumps(SceneGraph.model_json_schema())
        user_prompt = (
            f"Design a complete, contiguous 3D architectural SceneGraph for:\n"
            f"Prompt: {prompt}\n"
            f"Style preset: {style_preset}\n"
            f"Output ONLY valid JSON matching this JSON Schema:\n{schema_str}"
        )

        last_exc: Exception | None = None
        for model_id in self._llm_candidates():
            try:
                resp = client.chat_completion(
                    model=model_id,
                    messages=[
                        {"role": "system", "content": ARCHITECTURAL_SYSTEM_INSTRUCTION},
                        {"role": "user", "content": user_prompt},
                    ],
                    max_tokens=2600,
                    temperature=0.15,
                )
                raw = resp.choices[0].message.content or "{}"
                sg = SceneGraph.model_validate_json(_extract_json_payload(raw))
                if not sg.scene_id:
                    sg.scene_id = f"scene_{uuid.uuid4().hex[:8]}"
                sg.parser_backend = f"huggingface:{model_id}"
                sg.source_type = "text_prompt"
                sg.style_preset = style_preset
                return sg
            except Exception as exc:
                last_exc = exc

        raise RuntimeError(f"Hugging Face LLM models unavailable: {last_exc}")


class HuggingFaceAdapter(DepthAdapter, TextureAdapter):
    """Hugging Face Inference API adapter for Depth Anything v2 & Diffusion PBR textures."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.hf_token.strip())

    def _client(self) -> InferenceClient:
        return InferenceClient(token=self.settings.hf_token.strip(), timeout=15.0)

    def estimate_depth(self, image_bytes: bytes) -> bytes | None:
        if not self.is_configured():
            return None
        try:
            client = self._client()
            result = client.image_to_image(
                image=image_bytes,
                model=self.settings.hf_depth_model,
            )
            buf = io.BytesIO()
            result.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return None

    def generate_texture(self, prompt: str, size: int = 512) -> bytes | None:
        if not self.is_configured():
            return None
        try:
            client = self._client()
            img = client.text_to_image(
                prompt=f"seamless tileable architectural PBR albedo texture, top-down flat lighting, {prompt}",
                model=self.settings.hf_texture_model,
                width=size,
                height=size,
            )
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return None
