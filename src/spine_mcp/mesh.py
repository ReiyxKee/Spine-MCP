from dataclasses import dataclass

import cv2
import numpy as np
from scipy.spatial import Delaunay

ALPHA_THRESHOLD = 8
OUTLINE_MARGIN = 3
OUTLINE_TOLERANCE = 2.0
MAX_INFLUENCES = 4
MIN_WEIGHT = 0.04
WEIGHT_SHARPNESS = 4


@dataclass
class Mesh:
    points: np.ndarray
    hull: int
    triangles: np.ndarray
    edges: list


def build_mesh(alpha, spacing):
    height, width = alpha.shape
    outline = _split_edges(_outline(alpha), spacing)
    interior = _interior(outline, spacing, width, height)
    points, hull, triangles = _triangulate(outline, interior)
    edges = {tuple(sorted((int(a), int(b)))) for t in triangles for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
    return Mesh(points, hull, triangles, sorted(edges))


def _outline(alpha):
    mask = (alpha > ALPHA_THRESHOLD).astype(np.uint8)
    if not mask.any():
        raise ValueError("the picture is empty, so no mesh can be made")
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (OUTLINE_MARGIN * 2 + 1,) * 2)
    contours, _ = cv2.findContours(cv2.dilate(mask, kernel), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    contour = contours[0] if len(contours) == 1 else cv2.convexHull(np.vstack(contours))
    outline = cv2.approxPolyDP(contour, OUTLINE_TOLERANCE, True).reshape(-1, 2).astype(float)
    if len(outline) < 3:
        outline = cv2.boxPoints(cv2.minAreaRect(contour)).astype(float)
    following = np.roll(outline, -1, axis=0)
    area = (outline[:, 0] * following[:, 1] - following[:, 0] * outline[:, 1]).sum()
    return outline if area > 0 else outline[::-1]


def _split_edges(outline, spacing):
    points = []
    for start, end in zip(outline, np.roll(outline, -1, axis=0)):
        pieces = max(1, int(np.ceil(np.linalg.norm(end - start) / spacing)))
        points.extend(start + (end - start) * step / pieces for step in range(pieces))
    return np.array(points)


def _interior(outline, spacing, width, height):
    polygon = outline.astype(np.float32).reshape(-1, 1, 2)
    rows = np.arange(spacing / 2, height, spacing * 0.866)
    points = [
        (x, y)
        for index, y in enumerate(rows)
        for x in np.arange(spacing / 2 * (index % 2), width, spacing)
        if cv2.pointPolygonTest(polygon, (float(x), float(y)), True) > spacing * 0.45
    ]
    return np.array(points).reshape(-1, 2)


def _triangulate(outline, interior):
    while True:
        points = np.vstack([outline, interior])
        triangles = Delaunay(points).simplices
        present = {frozenset((int(a), int(b))) for t in triangles for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))}
        count = len(outline)
        missing = [i for i in range(count) if frozenset((i, (i + 1) % count)) not in present]
        if not missing:
            break
        outline = np.array([
            point
            for i in range(count)
            for point in ([outline[i], (outline[i] + outline[(i + 1) % count]) / 2] if i in missing else [outline[i]])
        ])
    polygon = outline.astype(np.float32).reshape(-1, 1, 2)
    kept = []
    for triangle in triangles:
        a, b, c = points[triangle]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        center = (a + b + c) / 3
        if abs(area) > 1e-6 and cv2.pointPolygonTest(polygon, (float(center[0]), float(center[1])), False) >= 0:
            kept.append(triangle if area > 0 else triangle[::-1])
    return points, len(outline), np.array(kept)


def bone_weights(points, segments):
    distances = np.array([_segment_distance(points, start, end) for start, end in segments]).T + 1
    weights = (distances.min(axis=1, keepdims=True) / distances) ** WEIGHT_SHARPNESS
    return limit_influences(weights / weights.sum(axis=1, keepdims=True))


def limit_influences(weights):
    weights = weights.copy()
    for row in weights:
        row[np.argsort(row)[:-MAX_INFLUENCES]] = 0
        row[row < MIN_WEIGHT] = 0
    return weights / weights.sum(axis=1, keepdims=True)


def _segment_distance(points, start, end):
    start, end = np.asarray(start, float), np.asarray(end, float)
    direction = end - start
    length = direction @ direction
    along = np.zeros(len(points)) if length == 0 else np.clip((points - start) @ direction / length, 0, 1)
    return np.linalg.norm(points - (start + along[:, None] * direction), axis=1)
