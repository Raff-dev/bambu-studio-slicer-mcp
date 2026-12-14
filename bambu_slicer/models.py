"""Read local geometry only. Embedded print profiles and G-code are ignored."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import trimesh
from lxml import etree

LIMIT = 128 * 1024**2


def model_path(root: Path, model: str, *, sliced: bool = False) -> Path:
    path = (root / model).resolve()
    if Path(model).is_absolute() or not path.is_relative_to(root):
        raise ValueError("Use a path relative to the configured model directory")
    allowed = {".gcode", ".3mf"} if sliced else {".stl", ".3mf"}
    if path.suffix.lower() not in allowed or not path.is_file():
        raise ValueError(
            "Expected sliced 3MF or G-code"
            if sliced
            else "Expected an existing STL or 3MF"
        )
    if path.stat().st_size > LIMIT:
        raise ValueError("Model exceeds 128 MiB")
    return path


def read_3mf(data):
    """Resolve build items, including Bambu's cross-file components."""
    docs = {}
    with ZipFile(data) as archive:
        # Bambu stores cuts, modifiers and support blockers as extra meshes.
        # Flattening them would create unintended solid parts.
        for item in archive.infolist():
            if item.filename.lower() == "metadata/model_settings.config":
                if item.file_size > LIMIT:
                    raise ValueError("Oversized model metadata")
                meta = etree.fromstring(
                    archive.read(item),
                    etree.XMLParser(
                        resolve_entities=False, no_network=True, load_dtd=False
                    ),
                )
                if meta.getroottree().docinfo.doctype:
                    raise ValueError("Unexpected DTD in model metadata")
                for part in meta.iter("{*}part"):
                    if part.get("subtype", "normal_part") != "normal_part":
                        raise ValueError(
                            "Export plain geometry without negative volumes or modifiers"
                        )
        members = [
            i for i in archive.infolist() if i.filename.lower().endswith(".model")
        ]
        if len(members) > 256 or sum(i.file_size for i in members) > LIMIT:
            raise ValueError("3MF model data exceeds limits")
        for item in members:
            xml = etree.fromstring(
                archive.read(item),
                etree.XMLParser(
                    resolve_entities=False, no_network=True, load_dtd=False
                ),
            )
            if (
                xml.getroottree().docinfo.doctype
                or xml.get("unit", "millimeter") != "millimeter"
            ):
                raise ValueError("Only millimetre 3MF without DTD is supported")
            key = item.filename.lower()
            if key in docs:
                raise ValueError("Duplicate 3MF part")
            docs[key] = xml

    meshes = []
    remaining = 2_000_000

    def visit(part, ref, parent, depth):
        nonlocal remaining
        if depth > 25 or len(meshes) >= 512:
            raise ValueError("Too many components or cyclic 3MF")
        target = ref.get(
            "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
        )
        if target:
            part = target.lstrip("/").lower()
        matrix = np.eye(4)
        if ref.get("transform"):
            matrix[:3, :] = (
                np.array(ref.get("transform").split(), float).reshape(4, 3).T
            )
        matrix = parent @ matrix
        obj = next(
            o
            for o in docs[part].findall("./{*}resources/{*}object")
            if o.get("id") == ref.get("objectid")
        )
        mesh = obj.find("{*}mesh")
        if mesh is None:
            components = obj.findall("./{*}components/{*}component")
            if not components:
                raise ValueError("Missing component geometry")
            for child in components:
                visit(part, child, matrix, depth + 1)
            return
        vertices = [[float(v.get(k)) for k in "xyz"] for v in mesh.find("{*}vertices")]
        faces = [
            [int(t.get(k)) for k in ("v1", "v2", "v3")]
            for t in mesh.find("{*}triangles")
        ]
        remaining -= len(faces)
        if remaining < 0 or np.min(faces) < 0 or np.max(faces) >= len(vertices):
            raise ValueError("Invalid or excessive triangles")
        meshes.append(trimesh.Trimesh(vertices, faces).apply_transform(matrix))

    main = "3d/3dmodel.model"
    for item in docs[main].findall("./{*}build/{*}item"):
        if item.get("printable", "1") not in {"0", "false"}:
            visit(main, item, np.eye(4), 0)
    if not meshes:
        raise ValueError("No printable geometry")
    return trimesh.util.concatenate(meshes)


def load(root, model):
    path = model_path(root, model)
    data = BytesIO(path.read_bytes())
    try:
        if path.suffix.lower() == ".3mf":
            mesh = read_3mf(data)
        else:
            mesh = trimesh.load_mesh(data, file_type="stl")
        if mesh.is_empty or not np.isfinite(mesh.vertices).all():
            raise ValueError
        return mesh
    except Exception as exc:
        raise ValueError(
            "Invalid, unsupported or oversized model. Export simple solids without modifiers or negative volumes."
        ) from exc
