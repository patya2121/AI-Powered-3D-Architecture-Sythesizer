from __future__ import annotations

from pathlib import Path
import numpy as np
import trimesh
from PIL import Image
from trimesh.visual.material import PBRMaterial
from trimesh.visual.texture import TextureVisuals

from app.schemas.scene_graph import PBRMaterialSpec


class MeshExporter:
    """Module 2/4: Applies PBR UVs/materials and exports .glb, .gltf, .obj, and .ply."""

    def apply_pbr_and_export(
        self,
        *,
        scene: trimesh.Scene,
        mesh_materials: dict[str, str],
        material_specs: dict[str, PBRMaterialSpec],
        textures_dir: Path,
        exports_dir: Path,
        export_url_prefix: str,
        use_xatlas: bool = False,
    ) -> dict[str, str]:
        exports_dir.mkdir(parents=True, exist_ok=True)
        loaded_pbr: dict[str, PBRMaterial] = {}

        for mat_name, spec in material_specs.items():
            albedo_img = Image.open(textures_dir / f"{mat_name}_albedo.png").convert("RGB")
            normal_img = Image.open(textures_dir / f"{mat_name}_normal.png").convert("RGB")
            rough_img = Image.open(textures_dir / f"{mat_name}_roughness.png").convert("L")
            base_color_factor = [255, 255, 255, 110 if "glass" in mat_name else 255]

            loaded_pbr[mat_name] = PBRMaterial(
                name=mat_name,
                baseColorTexture=albedo_img,
                normalTexture=normal_img,
                metallicRoughnessTexture=rough_img,
                baseColorFactor=base_color_factor,
                roughnessFactor=spec.roughness_factor,
                metallicFactor=spec.metallic_factor,
                alphaMode="BLEND" if "glass" in mat_name else "OPAQUE",
            )

        # Assign metric planar UVs (or xatlas unwrap) and PBR materials to every mesh
        for node_name, geom in scene.geometry.items():
            if not isinstance(geom, trimesh.Trimesh) or len(geom.vertices) == 0:
                continue
            mat_name = mesh_materials.get(node_name, "plaster_warm")
            pbr_mat = loaded_pbr.get(mat_name)
            uvs = self._compute_uvs(geom, use_xatlas=use_xatlas and node_name.startswith("furn_"))
            if pbr_mat is not None:
                geom.visual = TextureVisuals(uv=uvs, material=pbr_mat)

        # Export GLB (binary glTF 2.0 with embedded PBR textures)
        glb_path = exports_dir / "scene.glb"
        glb_path.write_bytes(scene.export(file_type="glb"))

        # Export GLTF (JSON glTF + .bin buffers)
        gltf_path = exports_dir / "scene.gltf"
        gltf_data = scene.export(file_type="gltf")
        if isinstance(gltf_data, dict):
            for fname, content in gltf_data.items():
                out_f = gltf_path if fname.endswith(".gltf") else (exports_dir / fname)
                if isinstance(content, (bytes, bytearray)):
                    out_f.write_bytes(content)
                else:
                    out_f.write_text(str(content), encoding="utf-8")
        elif isinstance(gltf_data, (bytes, bytearray)):
            gltf_path.write_bytes(gltf_data)
        else:
            gltf_path.write_text(str(gltf_data), encoding="utf-8")

        # Export unified OBJ + PLY mesh
        merged = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
        obj_path = exports_dir / "scene.obj"
        obj_out = merged.export(file_type="obj")
        if isinstance(obj_out, (bytes, bytearray)):
            obj_path.write_bytes(obj_out)
        else:
            obj_path.write_text(str(obj_out), encoding="utf-8")

        ply_mesh_path = exports_dir / "scene_mesh.ply"
        ply_mesh_path.write_bytes(merged.export(file_type="ply"))

        return {
            "glb": f"{export_url_prefix}/scene.glb",
            "gltf": f"{export_url_prefix}/scene.gltf",
            "obj": f"{export_url_prefix}/scene.obj",
            "ply": f"{export_url_prefix}/scene_mesh.ply",
        }

    def _compute_uvs(self, mesh: trimesh.Trimesh, use_xatlas: bool = False) -> np.ndarray:
        """Compute clean metric triplanar UVs (or xatlas UV unwrap when requested)."""
        if use_xatlas:
            try:
                import xatlas

                _, _, uvs = xatlas.parametrize(mesh.vertices, mesh.faces)
                if len(uvs) == len(mesh.vertices):
                    return uvs.astype(np.float32)
            except Exception:
                pass

        verts = mesh.vertices
        norms = np.abs(mesh.vertex_normals)
        uvs = np.zeros((len(verts), 2), dtype=np.float32)

        # Triplanar UV projection in meters (~0.5 repeat per meter)
        y_dom = (norms[:, 1] >= norms[:, 0]) & (norms[:, 1] >= norms[:, 2])
        x_dom = (norms[:, 0] >= norms[:, 1]) & (norms[:, 0] >= norms[:, 2]) & (~y_dom)
        z_dom = ~(y_dom | x_dom)

        scale = 0.55
        uvs[y_dom, 0] = verts[y_dom, 0] * scale
        uvs[y_dom, 1] = verts[y_dom, 2] * scale

        uvs[x_dom, 0] = verts[x_dom, 2] * scale
        uvs[x_dom, 1] = verts[x_dom, 1] * scale

        uvs[z_dom, 0] = verts[z_dom, 0] * scale
        uvs[z_dom, 1] = verts[z_dom, 1] * scale
        return uvs
