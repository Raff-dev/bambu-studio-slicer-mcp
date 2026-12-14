"""Conservative mesh diagnostics and deterministic single-plate packing."""

from math import isfinite, pi

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

EPS = 1e-6


def _ray(triangles, origin, direction):
    """Distances to triangle hits along a single ray, excluding its origin."""
    a, b, c = triangles.transpose(1, 0, 2)
    u, v = b - a, c - a
    cross = np.cross(direction, v)
    det = np.einsum("ij,ij->i", u, cross)
    det[abs(det) < 1e-12] = np.nan
    offset = origin - a
    s = np.einsum("ij,ij->i", offset, cross) / det
    q = np.cross(offset, u)
    t = (q @ direction) / det
    distance = np.einsum("ij,ij->i", v, q) / det
    hit = (s >= -EPS) & (t >= -EPS) & (s + t <= 1 + EPS) & (distance > EPS)
    return distance[hit]


def _thickness(mesh):
    # Bound total intersection work, even for detailed meshes. Include large
    # planar surfaces and evenly spaced samples of small features.
    count = len(mesh.faces)
    budget = min(count, 128, max(4, 3_000_000 // count))
    largest = min(count, max(1, budget // 4))
    ids = np.union1d(
        np.argpartition(mesh.area_faces, -largest)[-largest:],
        np.linspace(0, count - 1, budget, dtype=int),
    )
    tris = np.asarray(mesh.triangles)
    centers = tris[ids].mean(axis=1)
    best = np.inf
    for point, normal in zip(centers, mesh.face_normals[ids]):
        for start in range(0, count, 32768):
            distances = _ray(tris[start : start + 32768], point, -normal)
            best = min(best, distances.min(initial=np.inf))
    return round(float(best), 4) if isfinite(best) else None


def _side_groups(mesh, axis):
    # Cylindrical sidewalls share vertices, separated from caps and chamfers.
    faces = mesh.faces[abs(mesh.face_normals[:, axis]) < EPS]
    if not len(faces):
        return
    ids, local = np.unique(faces.ravel(), return_inverse=True)
    links = local.reshape(-1, 3)
    graph = coo_matrix(
        (np.ones(len(local), dtype=bool), (local, np.roll(links, 1, axis=1).ravel())),
        shape=(len(ids), len(ids)),
    )
    _, labels = connected_components(graph, directed=False)
    groups = labels[links[:, 0]]
    order = np.argsort(groups)
    counts = np.bincount(groups)
    ends = np.cumsum(counts)
    for k in np.flatnonzero(counts >= 16):
        yield faces[order[ends[k] - counts[k] : ends[k]]]


def _holes(mesh):
    """Find inward-facing circular bores parallel to X, Y or Z with clear axes."""
    holes = {}
    triangles = np.asarray(mesh.triangles)
    checks = 0
    for axis, vector in enumerate(np.eye(3)):
        xy = [j for j in range(3) if j != axis]
        # Filter candidate triangles for the axis test using projected bounds.
        bounds = None
        for faces in _side_groups(mesh, axis):
            vertices = mesh.vertices[np.unique(faces)]
            points = np.unique(vertices[:, xy], axis=0)
            if len(points) < 8:
                continue
            center = points.mean(axis=0)
            points -= center
            rhs = (points**2).sum(axis=1)
            solution = np.linalg.lstsq(
                np.c_[2 * points, np.ones(len(points))], rhs, rcond=None
            )[0]
            points -= solution[:2]
            center += solution[:2]
            radii = np.linalg.norm(points, axis=1)
            radius = float(radii.mean())
            if radius < EPS or abs(radii - radius).max() > max(0.002, 0.001 * radius):
                continue
            angles = np.sort(np.arctan2(points[:, 1], points[:, 0]))
            if np.diff(np.r_[angles, angles[0] + 2 * pi]).max() > pi / 4 + 0.001:
                continue
            a, b, c = mesh.vertices[faces[0]]
            if np.dot(np.cross(b - a, c - a)[xy], a[xy] - center) >= 0:
                continue
            if bounds is None:
                bounds = (triangles.min(axis=1)[:, xy], triangles.max(axis=1)[:, xy])
            checks += 1
            if checks > min(512, max(8, 24_000_000 // len(triangles))):
                return list(holes.values()), True
            candidate = ((bounds[0] <= center + EPS) & (bounds[1] >= center - EPS)).all(
                axis=1
            )
            origin = mesh.bounds[0].copy() - 1
            origin[xy] = center
            if _ray(triangles[candidate], origin, vector).size:
                continue  # blind hole or blocked axis
            lo, hi = vertices[:, axis].min(), vertices[:, axis].max()
            origin[axis] = (lo + hi) / 2
            key = (axis, *center.round(3))
            if key not in holes or holes[key]["diameter_mm"] > radius * 2:
                holes[key] = {
                    "axis": "XYZ"[axis],
                    "center_mm": origin.round(4).tolist(),
                    "diameter_mm": round(2 * radius, 4),
                    "bore_length_mm": round(float(hi - lo), 4),
                }
    return list(holes.values()), False


def _areas(mesh, axis, sign):
    bottom = mesh.bounds[int(sign < 0), axis]
    contact = (np.abs(mesh.vertices[:, axis] - bottom) <= EPS)[mesh.faces].all(axis=1)
    steep = (sign * mesh.face_normals[:, axis] < -np.sqrt(0.5) - EPS) & ~contact
    return float(mesh.area_faces[contact].sum()), float(mesh.area_faces[steep].sum())


def analyze(mesh: trimesh.Trimesh, nozzle_mm: float = 0.4) -> dict:
    """Screen the current orientation. Results are geometric hints, not guarantees."""
    if mesh.is_empty or not isfinite(nozzle_mm) or nozzle_mm <= 0:
        raise ValueError("Expected a non-empty mesh and a positive nozzle diameter")
    contact, overhang = _areas(mesh, 2, 1)
    holes, partial = _holes(mesh)
    wall = _thickness(mesh) if mesh.is_volume else None
    warnings = []
    if not mesh.is_volume:
        warnings.append(
            "Mesh is open or has invalid volume or winding. Check geometry before slicing."
        )
    if partial:
        warnings.append(
            "Circular bore scan reached its work limit. Results are partial."
        )
    if contact <= EPS:
        warnings.append("No flat contact surface in this orientation.")
    if overhang > EPS:
        warnings.append(
            "Downward faces exceed 45 degrees from vertical. Review bridges and supports."
        )
    if wall is not None and wall < nozzle_mm:
        warnings.append(
            "Sampled thickness below nozzle diameter. Check for missing extrusion paths."
        )
    return {
        "through_holes": holes,
        "minimum_sampled_wall_mm": wall,
        "nozzle_mm": nozzle_mm,
        "bed_contact_area_mm2": round(contact, 4),
        "overhang_area_mm2": round(overhang, 4),
        "warnings": warnings,
    }


def _orientations(mesh, auto):
    # Candidate bed normals. Rank 90-degree poses by contact, overhang and height.
    for axis, sign in (
        [(2, 1), (2, -1), (0, 1), (0, -1), (1, 1), (1, -1)] if auto else [(2, 1)]
    ):
        matrix = trimesh.geometry.align_vectors(sign * np.eye(3)[axis], [0, 0, 1])
        contact, overhang = _areas(mesh, axis, sign) if auto else (0, 0)
        for turn in (False, True):
            if turn:
                matrix = (
                    trimesh.transformations.rotation_matrix(pi / 2, [0, 0, 1]) @ matrix
                )
            size = abs(matrix[:3, :3]).round() @ mesh.extents
            yield (contact <= EPS, round(overhang - contact, 6), size[2]), size, matrix


def _remaining(rects, taken):
    """Split every free rectangle touching the placed footprint and remove subsets."""
    x, y, r, t = taken
    pieces = set()
    for a, b, c, d in rects:
        if x >= c - EPS or y >= d - EPS or r <= a + EPS or t <= b + EPS:
            pieces.add((a, b, c, d))
            continue
        if a + EPS < x:
            pieces.add((a, b, x, d))
        if b + EPS < y:
            pieces.add((a, b, c, y))
        if r + EPS < c:
            pieces.add((r, b, c, d))
        if t + EPS < d:
            pieces.add((a, t, c, d))
    result = []
    for rect in sorted(pieces, key=lambda p: (p[0], p[1], -p[2], -p[3])):
        a, b, c, d = rect
        if not any(j <= b and k >= c and l >= d for _, j, k, l in result):
            result.append(rect)
    return result


def place(
    parts: list[tuple[trimesh.Trimesh, int]],
    bed: tuple[float, float, float],
    gap: float,
    margin: float,
    auto_orient: bool = False,
) -> list[trimesh.Trimesh]:
    """Pack conservative XY bounding boxes on a rectangular bed. Preserve copy order."""
    width, depth, height = bed
    if (
        not all(map(isfinite, (*bed, gap, margin)))
        or min(bed) <= 0
        or min(gap, margin) < 0
    ):
        raise ValueError("Invalid bed dimensions, gap or margin")
    if not parts or any(type(n) is not int or n < 1 for _, n in parts):
        raise ValueError("Provide at least one part and positive integer copy counts")
    poses = [list(_orientations(mesh, auto_orient)) for mesh, _ in parts]
    inputs = [idx for idx, (_, n) in enumerate(parts) for _ in range(n)]
    order = sorted(
        range(len(inputs)),
        key=lambda i: tuple(sorted(parts[inputs[i]][0].extents, reverse=True)),
        reverse=True,
    )
    out = [None] * len(order)
    free = [(margin, margin, width - margin + gap, depth - margin + gap)]
    for i in order:
        idx = inputs[i]
        best = None
        for score, (w, d, h), matrix in poses[idx]:
            if h > height + EPS:
                continue
            for x, y, right, top in free:
                dx, dy = right - x - w - gap, top - y - d - gap
                if min(dx, dy) < -EPS:
                    continue
                # Grow a compact group near the centre rather than filling
                # an entire edge before adding the next row.
                reach = max(x + w, 1.35 * (y + d)) if len(order) > 1 else 0
                rank = (score, reach, y, x, min(dx, dy), max(dx, dy))
                if best is None or rank < best[0]:
                    best = (rank, matrix, (x, y, x + w + gap, y + d + gap))
        if best is None:
            raise ValueError(
                "Could not fit all parts on one plate. Reduce copies, margin or gap."
            )
        _, matrix, taken = best
        free = _remaining(free, taken)
        mesh = parts[idx][0].copy().apply_transform(matrix)
        mesh.apply_translation([taken[0], taken[1], 0] - mesh.bounds[0])
        out[i] = mesh
    corner = np.max([m.bounds[1] for m in out], axis=0)
    offset = [(width - margin - corner[0]) / 2, (depth - margin - corner[1]) / 2, 0]
    return [mesh.apply_translation(offset) for mesh in out]
