from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image

from app.adapters.base import AdapterRegistry
from app.schemas.scene_graph import PBRMaterialSpec


STYLE_PALETTES: dict[str, dict[str, tuple[int, int, int]]] = {
    "modern_warm": {
        "oak_hardwood": (188, 146, 102),
        "walnut_hardwood": (118, 82, 56),
        "plaster_warm": (240, 234, 222),
        "ceramic_tile": (205, 221, 228),
        "travertine_tile": (222, 211, 192),
        "stone_paver": (176, 178, 179),
        "marble_quartz": (242, 240, 236),
        "fabric_linen": (218, 210, 196),
        "fabric_rug": (205, 193, 172),
        "wood_oak": (175, 134, 92),
        "wood_walnut": (106, 72, 48),
        "brushed_steel": (188, 193, 198),
        "brushed_brass": (196, 162, 92),
        "ceramic_white": (246, 247, 248),
        "foliage_green": (76, 128, 72),
        "glass_railing": (180, 215, 230),
    },
    "scandinavian_light": {
        "oak_hardwood": (214, 186, 148),
        "walnut_hardwood": (152, 120, 92),
        "plaster_warm": (247, 246, 242),
        "ceramic_tile": (222, 230, 234),
        "travertine_tile": (235, 231, 222),
        "stone_paver": (194, 196, 196),
        "marble_quartz": (248, 248, 246),
        "fabric_linen": (228, 226, 220),
        "fabric_rug": (218, 214, 206),
        "wood_oak": (204, 172, 132),
        "wood_walnut": (136, 106, 80),
        "brushed_steel": (198, 202, 206),
        "brushed_brass": (204, 176, 112),
        "ceramic_white": (250, 250, 250),
        "foliage_green": (86, 136, 82),
        "glass_railing": (192, 222, 235),
    },
    "minimalist_concrete": {
        "oak_hardwood": (162, 144, 124),
        "walnut_hardwood": (96, 82, 70),
        "plaster_warm": (218, 220, 222),
        "ceramic_tile": (182, 188, 192),
        "travertine_tile": (190, 190, 188),
        "stone_paver": (146, 148, 150),
        "marble_quartz": (224, 225, 226),
        "fabric_linen": (175, 178, 182),
        "fabric_rug": (160, 162, 165),
        "wood_oak": (146, 126, 106),
        "wood_walnut": (84, 70, 60),
        "brushed_steel": (168, 172, 178),
        "brushed_brass": (164, 144, 102),
        "ceramic_white": (240, 242, 244),
        "foliage_green": (70, 114, 68),
        "glass_railing": (165, 198, 214),
    },
    "luxury_marble": {
        "oak_hardwood": (132, 94, 62),
        "walnut_hardwood": (86, 56, 36),
        "plaster_warm": (242, 238, 230),
        "ceramic_tile": (226, 224, 220),
        "travertine_tile": (236, 228, 216),
        "stone_paver": (164, 162, 160),
        "marble_quartz": (246, 244, 240),
        "fabric_linen": (224, 214, 198),
        "fabric_rug": (198, 182, 158),
        "wood_oak": (124, 88, 56),
        "wood_walnut": (76, 48, 30),
        "brushed_steel": (196, 200, 205),
        "brushed_brass": (212, 176, 92),
        "ceramic_white": (248, 248, 248),
        "foliage_green": (68, 118, 66),
        "glass_railing": (184, 216, 232),
    },
}


def _tileable_fbm(size: int, seed: int, octaves: int = 4) -> np.ndarray:
    """Generate a seamless periodic 2D FBM noise array in [0, 1]."""
    rng = np.random.default_rng(seed)
    acc = np.zeros((size, size), dtype=np.float32)
    amp = 1.0
    total_amp = 0.0
    for oct_i in range(octaves):
        freq = 2 ** (oct_i + 2)
        grid = rng.random((freq, freq), dtype=np.float32)
        # Tile periodically via FFT / bilinear wrap
        ys = np.linspace(0, freq, size, endpoint=False)
        xs = np.linspace(0, freq, size, endpoint=False)
        y0 = np.floor(ys).astype(int) % freq
        x0 = np.floor(xs).astype(int) % freq
        y1 = (y0 + 1) % freq
        x1 = (x0 + 1) % freq
        fy = (ys - np.floor(ys))[:, None]
        fx = (xs - np.floor(xs))[None, :]
        # Smoothstep interpolation
        fy = fy * fy * (3.0 - 2.0 * fy)
        fx = fx * fx * (3.0 - 2.0 * fx)

        c00 = grid[np.ix_(y0, x0)]
        c10 = grid[np.ix_(y0, x1)]
        c01 = grid[np.ix_(y1, x0)]
        c11 = grid[np.ix_(y1, x1)]
        interp = (c00 * (1 - fx) + c10 * fx) * (1 - fy) + (c01 * (1 - fx) + c11 * fx) * fy
        acc += interp * amp
        total_amp += amp
        amp *= 0.5
    return np.clip(acc / max(total_amp, 1e-6), 0.0, 1.0)


def _height_to_normal(height: np.ndarray, strength: float = 2.4) -> np.ndarray:
    """Convert periodic heightmap in [0, 1] to tangent-space RGB normal map uint8."""
    dx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5 * strength
    dy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5 * strength
    nz = np.ones_like(height)
    norm = np.sqrt(dx * dx + dy * dy + nz * nz) + 1e-6
    nx = (-dx / norm) * 0.5 + 0.5
    ny = (-dy / norm) * 0.5 + 0.5
    nz_out = (nz / norm) * 0.5 + 0.5
    rgb = np.stack([nx, ny, nz_out], axis=-1)
    return np.clip(rgb * 255.0, 0, 255).astype(np.uint8)


class MaterialSynthesizer:
    """Module 3: Generates seamless tileable PBR maps (Albedo, Normal, Roughness, AO)."""

    def __init__(self, registry: AdapterRegistry) -> None:
        self.registry = registry

    def synthesize_all(
        self,
        *,
        material_names: set[str],
        style_preset: str,
        textures_dir: Path,
        url_prefix: str,
        tex_size: int = 256,
        use_remote_textures: bool = False,
    ) -> dict[str, PBRMaterialSpec]:
        textures_dir.mkdir(parents=True, exist_ok=True)
        palette = STYLE_PALETTES.get(style_preset, STYLE_PALETTES["modern_warm"])
        specs: dict[str, PBRMaterialSpec] = {}

        for idx, mat_name in enumerate(sorted(material_names)):
            base_rgb = palette.get(mat_name, (212, 206, 196))
            spec = self._synthesize_single(
                mat_name=mat_name,
                base_rgb=base_rgb,
                seed=100 + idx * 17,
                textures_dir=textures_dir,
                url_prefix=url_prefix,
                tex_size=tex_size,
                use_remote_textures=use_remote_textures,
            )
            specs[mat_name] = spec

        return specs

    def _synthesize_single(
        self,
        *,
        mat_name: str,
        base_rgb: tuple[int, int, int],
        seed: int,
        textures_dir: Path,
        url_prefix: str,
        tex_size: int,
        use_remote_textures: bool,
    ) -> PBRMaterialSpec:
        source = "local_procedural"
        albedo_path = textures_dir / f"{mat_name}_albedo.png"
        normal_path = textures_dir / f"{mat_name}_normal.png"
        rough_path = textures_dir / f"{mat_name}_roughness.png"
        ao_path = textures_dir / f"{mat_name}_ao.png"
        metadata_path = textures_dir / f"{mat_name}_spec.json"
        if all(path.exists() for path in (albedo_path, normal_path, rough_path, ao_path, metadata_path)):
            try:
                return PBRMaterialSpec.model_validate_json(metadata_path.read_text(encoding="utf-8"))
            except Exception:
                pass

        # Optional Hugging Face diffusion texture synthesis for key architectural surfaces
        if use_remote_textures and self.registry.huggingface.is_configured() and mat_name in {
            "oak_hardwood",
            "marble_quartz",
            "ceramic_tile",
            "plaster_warm",
        }:
            remote_bytes = self.registry.huggingface.generate_texture(mat_name.replace("_", " "), size=512)
            if remote_bytes:
                albedo_path.write_bytes(remote_bytes)
                source = "huggingface_diffusion"

        noise = _tileable_fbm(tex_size, seed=seed, octaves=4)
        fine_noise = _tileable_fbm(tex_size, seed=seed + 5, octaves=3)
        yy, xx = np.mgrid[0:tex_size, 0:tex_size]

        height = noise * 0.65 + fine_noise * 0.35
        rough_base = 0.68
        metallic = 0.04
        repeat = [2.0, 2.0]
        normal_strength = 2.0

        if "hardwood" in mat_name or "wood" in mat_name:
            # Wood plank grain + subtle plank seams
            grain = np.sin((yy / tex_size) * 28.0 * np.pi + noise * 6.5) * 0.5 + 0.5
            plank_seams_y = ((yy % max(tex_size // 4, 16)) < 2).astype(np.float32)
            plank_seams_x = (((xx + (yy // max(tex_size // 4, 16)) * (tex_size // 3)) % max(tex_size // 2, 32)) < 2).astype(np.float32)
            grout = np.clip(plank_seams_y + plank_seams_x, 0, 1)
            height = grain * 0.45 + noise * 0.35 - grout * 0.45
            tone = 0.84 + 0.28 * grain - 0.35 * grout
            rough_base = 0.52
            repeat = [1.5, 1.5]
            normal_strength = 2.6
        elif "tile" in mat_name or "paver" in mat_name:
            step = max(tex_size // 4, 16)
            grout = ((xx % step) < 3) | ((yy % step) < 3)
            grout_f = grout.astype(np.float32)
            height = (noise * 0.4 + fine_noise * 0.2) * (1.0 - grout_f) - grout_f * 0.55
            tone = 0.92 + 0.16 * noise - 0.28 * grout_f
            rough_base = 0.36 if "ceramic" in mat_name else 0.78
            repeat = [2.5, 2.5]
            normal_strength = 3.2
        elif "marble" in mat_name:
            vein = np.abs(np.sin((xx + yy * 0.6) / tex_size * 5.0 * np.pi + noise * 5.2))
            vein = np.power(1.0 - vein, 4.0)
            tone = 1.0 - vein * 0.24 + (fine_noise - 0.5) * 0.04
            height = fine_noise * 0.18 - vein * 0.08
            rough_base = 0.22
            normal_strength = 1.0
        elif "fabric" in mat_name or "rug" in mat_name:
            weave = ((np.sin(xx * 0.9) + np.sin(yy * 0.9)) * 0.25 + 0.5)
            height = weave * 0.55 + fine_noise * 0.45
            tone = 0.88 + 0.18 * weave + (noise - 0.5) * 0.12
            rough_base = 0.90
            repeat = [3.0, 3.0]
            normal_strength = 2.8
        elif "steel" in mat_name or "brass" in mat_name:
            streak = _tileable_fbm(tex_size, seed=seed + 11, octaves=2)
            streak = np.mean(streak, axis=1, keepdims=True) * 0.7 + fine_noise * 0.3
            height = streak
            tone = 0.88 + 0.22 * streak
            rough_base = 0.28
            metallic = 0.85
            normal_strength = 1.2
        else:
            # Matte plaster / ceramic / glass
            tone = 0.94 + (noise - 0.5) * 0.10
            height = fine_noise * 0.35 + noise * 0.25
            rough_base = 0.82 if "plaster" in mat_name else 0.20

        if not albedo_path.exists():
            albedo = np.stack([
                np.clip(base_rgb[0] * tone, 0, 255),
                np.clip(base_rgb[1] * tone, 0, 255),
                np.clip(base_rgb[2] * tone, 0, 255),
            ], axis=-1).astype(np.uint8)
            Image.fromarray(albedo, mode="RGB").save(albedo_path)

        normal_img = _height_to_normal(height, strength=normal_strength)
        Image.fromarray(normal_img, mode="RGB").save(normal_path)

        rough_arr = np.clip((rough_base + (0.5 - height) * 0.18) * 255.0, 15, 250).astype(np.uint8)
        Image.fromarray(rough_arr, mode="L").save(rough_path)

        ao_arr = np.clip((0.76 + 0.24 * np.clip(height + 0.25, 0, 1)) * 255.0, 60, 255).astype(np.uint8)
        Image.fromarray(ao_arr, mode="L").save(ao_path)

        spec = PBRMaterialSpec(
            name=mat_name,
            category=mat_name.split("_")[0],
            albedo_url=f"{url_prefix}/{albedo_path.name}",
            normal_url=f"{url_prefix}/{normal_path.name}",
            roughness_url=f"{url_prefix}/{rough_path.name}",
            ao_url=f"{url_prefix}/{ao_path.name}",
            repeat=repeat,
            roughness_factor=round(rough_base, 2),
            metallic_factor=round(metallic, 2),
            source=source,
        )
        metadata_path.write_text(spec.model_dump_json(), encoding="utf-8")
        return spec
