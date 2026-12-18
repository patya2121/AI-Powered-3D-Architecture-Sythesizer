from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from app.config import Settings
from app.schemas.scene_graph import ProviderStatus, SceneGraph


class VisionSceneAdapter(ABC):
    """Adapter for multimodal floor-plan & text-prompt to SceneGraph parsing."""

    provider_id: str
    display_name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if API credentials are present."""

    @abstractmethod
    def parse_floorplan(
        self,
        image_bytes: bytes,
        mime_type: str,
        style_preset: str,
        cv_hints: dict[str, Any] | None = None,
    ) -> SceneGraph:
        """Parse a 2D floor plan image into a structured SceneGraph."""

    @abstractmethod
    def parse_text_prompt(
        self,
        prompt: str,
        style_preset: str,
    ) -> SceneGraph:
        """Synthesize a SceneGraph from a natural-language architectural prompt."""


class DepthAdapter(ABC):
    """Adapter for monocular depth estimation (e.g., Depth Anything v2)."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if remote API credentials are present."""

    @abstractmethod
    def estimate_depth(self, image_bytes: bytes) -> bytes | None:
        """Return PNG depth map bytes or None if unavailable."""


class TextureAdapter(ABC):
    """Adapter for generative PBR texture synthesis."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if API credentials are present."""

    @abstractmethod
    def generate_texture(self, prompt: str, size: int = 512) -> bytes | None:
        """Generate an albedo texture image as PNG bytes or None."""


class Asset3DAdapter(ABC):
    """Adapter for external 3D asset generation (Tripo / Meshy)."""

    provider_id: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if API credentials are present."""

    @abstractmethod
    def generate_glb(self, prompt: str, output_path: Path) -> Path | None:
        """Generate or fetch a GLB asset for the given prompt."""


class AdapterRegistry:
    """Central registry resolving active API adapters and local fallbacks."""

    def __init__(self, settings: Settings) -> None:
        from .gemini_adapter import GeminiSceneAdapter
        from .huggingface_adapter import HuggingFaceAdapter, HuggingFaceSceneAdapter
        from .openai_adapter import OpenAISceneAdapter
        from .tripo_meshy_adapter import MeshyAssetAdapter, TripoAssetAdapter

        self.settings = settings
        self.gemini = GeminiSceneAdapter(settings)
        self.openai = OpenAISceneAdapter(settings)
        self.huggingface = HuggingFaceAdapter(settings)
        self.huggingface_scene = HuggingFaceSceneAdapter(settings)
        self.tripo = TripoAssetAdapter(settings)
        self.meshy = MeshyAssetAdapter(settings)

    def get_scene_adapters(self, preferred: str = "auto") -> list[VisionSceneAdapter]:
        order: list[VisionSceneAdapter]
        if preferred == "gemini":
            order = [self.gemini]
        elif preferred == "huggingface":
            order = [self.huggingface_scene]
        elif preferred == "openai":
            order = [self.openai]
        elif preferred == "local":
            return []
        else:
            order = [self.gemini, self.huggingface_scene, self.openai]

        return [adapter for adapter in order if adapter.is_configured()]

    def get_scene_adapter(self, preferred: str = "auto") -> VisionSceneAdapter | None:
        adapters = self.get_scene_adapters(preferred)
        return adapters[0] if adapters else None

    def get_asset_adapter(self) -> Asset3DAdapter | None:
        for adapter in (self.tripo, self.meshy):
            if adapter.is_configured():
                return adapter
        return None

    def list_statuses(self) -> list[ProviderStatus]:
        return [
            ProviderStatus(
                id="local_cv",
                name="Local CV + Spatial Solver",
                role="Floor-plan segmentation, scene graph, 3D mesh, PBR & 3DGS",
                configured=True,
                mode="local_fallback",
                model="OpenCV + Shapely + Trimesh + Procedural PBR",
                notes="Always active offline; zero API keys required.",
            ),
            ProviderStatus(
                id="gemini",
                name="Google Gemini",
                role="Multimodal floor-plan & prompt -> SceneGraph",
                configured=self.gemini.is_configured(),
                mode="api" if self.gemini.is_configured() else "local_fallback",
                model=self.settings.gemini_model,
                notes="Set GEMINI_API_KEY in .env to enable Gemini 4 vision parsing.",
            ),
            ProviderStatus(
                id="openai",
                name="OpenAI Vision / Structured Output",
                role="Multimodal floor-plan & prompt -> SceneGraph",
                configured=self.openai.is_configured(),
                mode="api" if self.openai.is_configured() else "local_fallback",
                model=self.settings.openai_model,
                notes="Set OPENAI_API_KEY in .env to enable OpenAI vision parsing.",
            ),
            ProviderStatus(
                id="huggingface",
                name="Hugging Face Inference",
                role="Free Open LLM/VLM SceneGraph + Depth Anything v2 + PBR",
                configured=self.huggingface.is_configured(),
                mode="api" if self.huggingface.is_configured() else "local_fallback",
                model=f"{self.settings.hf_vlm_model} / {self.settings.hf_llm_model}",
                notes="Uses HF_TOKEN for open LLM/VLM parsing, depth & diffusion PBR textures.",
            ),
            ProviderStatus(
                id="tripo",
                name="Tripo3D",
                role="Text/Image-to-3D GLB furniture asset generation",
                configured=self.tripo.is_configured(),
                mode="api" if self.tripo.is_configured() else "local_fallback",
                model="tripo-v2",
                notes="Set TRIPO_API_KEY in .env to enable cloud 3D furniture assets.",
            ),
            ProviderStatus(
                id="meshy",
                name="Meshy",
                role="Text-to-3D GLB furniture asset generation",
                configured=self.meshy.is_configured(),
                mode="api" if self.meshy.is_configured() else "local_fallback",
                model="meshy-v2",
                notes="Set MESHY_API_KEY in .env to enable cloud 3D furniture assets.",
            ),
        ]
