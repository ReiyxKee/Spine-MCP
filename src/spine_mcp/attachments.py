import copy

import cv2
import numpy as np

from .geometry import number, to_local, world_matrices
from .mesh import ALPHA_THRESHOLD, build_mesh, limit_influences

EDGE_TOLERANCE = 1


def source_mesh(project, slot, attachment):
    if attachment.get("type") != "linkedmesh":
        return copy.deepcopy(attachment)
    skin = project.skin(attachment.get("skin", "default"))
    slot = attachment.get("slot", slot)
    source = source_mesh(project, slot, skin["attachments"][slot][attachment["source"]])
    return source | {"path": attachment["path"]}


def mesh_attachment(path, mesh, vertices, size):
    uvs = [number(value, 5) for point in mesh.points for value in (point[0] / size[0], point[1] / size[1])]
    return {
        "type": "mesh", "path": path, "uvs": uvs, "triangles": mesh.triangles.ravel().tolist(),
        "vertices": vertices, "hull": mesh.hull, "edges": [index * 2 for edge in mesh.edges for index in edge],
        "width": size[0], "height": size[1],
    }


def weighted_vertices(world, weights, names, matrices, index_of):
    vertices = []
    for point, row in zip(world, weights):
        used = np.flatnonzero(row)
        vertices.append(len(used))
        for column in used:
            name = names[column]
            x, y = to_local(matrices[name], point)
            vertices += [index_of[name], number(x), number(y), number(row[column], 5)]
    return vertices


def uncovered_pixels(mesh, alpha):
    height, width = alpha.shape
    drawn = np.zeros(alpha.shape, np.uint8)
    points = _picture_points(mesh, (width, height))
    for triangle in np.reshape(mesh["triangles"], (-1, 3)):
        cv2.fillConvexPoly(drawn, np.round(points[triangle]).astype(np.int32), 1)
    drawn = cv2.dilate(drawn, np.ones((EDGE_TOLERANCE * 2 + 1,) * 2, np.uint8))
    return int(((alpha > ALPHA_THRESHOLD) & (drawn == 0)).sum())


def inherit_mesh(bones, source, path, alpha, offset):
    height, width = alpha.shape
    base = _picture_points(source, (source["width"], source["height"]))
    triangles = np.reshape(source["triangles"], (-1, 3))
    sides = base[triangles] - base[np.roll(triangles, 1, axis=1)]
    mesh = build_mesh(alpha, float(np.median(np.linalg.norm(sides, axis=2))))
    corners, shares, reached = _closest_on_mesh(base, triangles, mesh.points + offset)

    def carry(positions):
        slope = np.linalg.lstsq(np.column_stack([base, np.ones(len(base))]), positions, rcond=None)[0][:2]
        return (positions[corners] * shares[..., None]).sum(axis=1) + (mesh.points + offset - reached) @ slope

    if len(source["vertices"]) == len(source["uvs"]):
        moved = carry(np.reshape(source["vertices"], (-1, 2)).astype(float))
        vertices = [number(value) for value in moved.ravel()]
    else:
        names, matrices = [bone["name"] for bone in bones], world_matrices(bones)
        world, weights = _world_vertices(source["vertices"], names, matrices)
        carried = limit_influences((weights[corners] * shares[..., None]).sum(axis=1))
        index_of = {name: index for index, name in enumerate(names)}
        vertices = weighted_vertices(carry(world), carried, names, matrices, index_of)
    return mesh_attachment(path, mesh, vertices, (width, height))


def _picture_points(mesh, size):
    return np.reshape(mesh["uvs"], (-1, 2)) * size


def _world_vertices(vertices, names, matrices):
    world, weights, position = [], [], 0
    while position < len(vertices):
        count = int(vertices[position])
        point, row = np.zeros(2), np.zeros(len(names))
        for bone, x, y, weight in np.reshape(vertices[position + 1:position + 1 + count * 4], (-1, 4)):
            point += (matrices[names[int(bone)]] @ [x, y, 1])[:2] * weight
            row[int(bone)] += weight
        world.append(point)
        weights.append(row)
        position += 1 + count * 4
    return np.array(world), np.array(weights)


def _closest_on_mesh(base, triangles, points):
    corners = base[triangles]
    area = np.abs(np.linalg.det(corners[:, 1:] - corners[:, :1]))
    triangles, corners = triangles[area > 1e-6], corners[area > 1e-6]
    columns = np.concatenate([corners.transpose(0, 2, 1), np.ones((len(corners), 1, 3))], axis=1)
    targets = np.column_stack([points, np.ones(len(points))])
    shares = np.einsum("tij,pj->pti", np.linalg.inv(columns), targets).clip(0)
    shares /= shares.sum(axis=2, keepdims=True)
    reached = np.einsum("ptc,tcd->ptd", shares, corners)
    best = np.linalg.norm(reached - points[:, None], axis=2).argmin(axis=1)
    rows = np.arange(len(points))
    return triangles[best], shares[rows, best], reached[rows, best]
