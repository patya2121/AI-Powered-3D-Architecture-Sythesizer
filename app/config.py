from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    hf_token: str = ""
    hf_llm_model: str = "Qwen/Qwen3.5-9B"
    hf_vlm_model: str = "Qwen/Qwen3-VL-8B-Instruct"
    hf_depth_model: str = "depth-anything/Depth-Anything-V2-Small-hf"
    hf_texture_model: str = "stabilityai/stable-diffusion-xl-base-1.0"

    tripo_api_key: str = ""
    meshy_api_key: str = ""

    default_ai_provider: str = "auto"

    host: str = "0.0.0.0"
    port: int = 8000
    output_dir: str = "outputs"

    @property
    def outputs_path(self) -> Path:
        p = Path(self.output_dir)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def samples_path(self) -> Path:
        p = BASE_DIR / "samples"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def web_path(self) -> Path:
        return BASE_DIR / "web"


@lru_cache
def get_settings() -> Settings:
    return Settings()
