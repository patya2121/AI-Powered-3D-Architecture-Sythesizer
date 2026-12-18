from __future__ import annotations

import time
from pathlib import Path
import httpx

from app.config import Settings
from .base import Asset3DAdapter


class TripoAssetAdapter(Asset3DAdapter):
    """Tripo3D API adapter for text-to-3D GLB furniture generation."""

    provider_id = "tripo"
    base_url = "https://api.tripo3d.ai/v2/openapi"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.tripo_api_key.strip())

    def generate_glb(self, prompt: str, output_path: Path) -> Path | None:
        if not self.is_configured():
            return None

        headers = {
            "Authorization": f"Bearer {self.settings.tripo_api_key.strip()}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(
                    f"{self.base_url}/task",
                    headers=headers,
                    json={"type": "text_to_model", "prompt": prompt},
                )
                resp.raise_for_status()
                task_id = resp.json()["data"]["task_id"]

                for _ in range(30):
                    time.sleep(2.0)
                    poll = client.get(f"{self.base_url}/task/{task_id}", headers=headers)
                    poll.raise_for_status()
                    data = poll.json().get("data", {})
                    if data.get("status") == "success":
                        glb_url = data.get("output", {}).get("model")
                        if glb_url:
                            dl = client.get(glb_url)
                            dl.raise_for_status()
                            output_path.parent.mkdir(parents=True, exist_ok=True)
                            output_path.write_bytes(dl.content)
                            return output_path
                        return None
                    if data.get("status") in {"failed", "cancelled"}:
                        return None
        except Exception:
            return None
        return None


class MeshyAssetAdapter(Asset3DAdapter):
    """Meshy API v2 adapter for untextured text-to-3D GLB furniture generation."""

    provider_id = "meshy"
    base_url = "https://api.meshy.ai/openapi/v2"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_configured(self) -> bool:
        return bool(self.settings.meshy_api_key.strip())

    def generate_glb(self, prompt: str, output_path: Path) -> Path | None:
        if not self.is_configured():
            return None

        headers = {
            "Authorization": f"Bearer {self.settings.meshy_api_key.strip()}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=60.0) as client:
                response = client.post(
                    f"{self.base_url}/text-to-3d",
                    headers=headers,
                    json={
                        "prompt": prompt,
                        "should_texture": False,
                        "target_formats": ["glb"],
                    },
                )
                response.raise_for_status()
                task_id = response.json().get("id")
                if not task_id:
                    return None

                deadline = time.monotonic() + 600.0
                retry_after = response.headers.get("Retry-After", "5")
                while time.monotonic() < deadline:
                    try:
                        wait_seconds = float(retry_after)
                    except (TypeError, ValueError):
                        wait_seconds = 5.0
                    time.sleep(min(max(wait_seconds, 1.0), 30.0))

                    poll = client.get(
                        f"{self.base_url}/tasks/{task_id}",
                        headers=headers,
                    )
                    poll.raise_for_status()
                    data = poll.json()
                    status = data.get("status")
                    if status == "SUCCEEDED":
                        output = data.get("output") or {}
                        glb_url = output.get("model_urls", {}).get("glb")
                        if not glb_url:
                            return None
                        download = client.get(glb_url)
                        download.raise_for_status()
                        output_path.parent.mkdir(parents=True, exist_ok=True)
                        output_path.write_bytes(download.content)
                        return output_path
                    if status in {"FAILED", "CANCELED", "CANCELLED", "EXPIRED"}:
                        return None
                    retry_after = poll.headers.get("Retry-After", "5")
        except Exception:
            return None
        return None