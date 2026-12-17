import math

import numpy as np


def bone_matrix(bone):
    rotation = math.radians(bone.get("rotation", 0))
    shear_x = math.radians(bone.get("shearX", 0))
    shear_y = math.radians(bone.get("shearY", 0))
    scale_x = bone.get("scaleX", 1)
    scale_y = bone.get("scaleY", 1)
    return np.array([
        [math.cos(rotation + shear_x) * scale_x, -math.sin(rotation + shear_y) * scale_y, bone.get("x", 0)],
        [math.sin(rotation + shear_x) * scale_x, math.cos(rotation + shear_y) * scale_y, bone.get("y", 0)],
        [0, 0, 1],
    ])


def world_matrices(bones):
    matrices = {}
    for bone in bones:
        parent = bone.get("parent")
        if parent is None:
            matrices[bone["name"]] = np.eye(3)
            continue
        if bone.get("inherit", "normal") != "normal":
            raise ValueError(
                f"Bone '{bone['name']}' uses inherit mode '{bone['inherit']}', which this tool cannot position"
            )
        matrices[bone["name"]] = matrices[parent] @ bone_matrix(bone)
    return matrices


def world_rotation(matrix):
    return math.degrees(math.atan2(matrix[1, 0], matrix[0, 0]))


def to_local(matrix, point):
    return (np.linalg.inv(matrix) @ np.array([point[0], point[1], 1]))[:2]


def normalize_degrees(value):
    return (value + 180) % 360 - 180


def number(value, digits=4):
    rounded = round(float(value), digits)
    return int(rounded) if rounded == int(rounded) else rounded


def rotate(x, y, degrees):
    angle = math.radians(degrees)
    return (
        x * math.cos(angle) - y * math.sin(angle),
        x * math.sin(angle) + y * math.cos(angle),
    )
