import math

import numpy as np
from PIL import Image, ImageDraw

from .attachments import mesh_attachment, weighted_vertices
from .geometry import normalize_degrees, number, to_local, world_matrices, world_rotation
from .mesh import bone_weights, build_mesh
from .skins import BORDER, picture_size, region_attachment


def apply_rig(project, bones, parts, ik, physics, hidden_parts):
    layout = project.layout
    if layout["origin"] is None:
        raise ValueError("This project came from an existing Spine file. Its rig is kept as the artist made it")
    new_bones, matrices, segments = _build_bones(project, bones)
    by_part = _check_parts(layout["order"], parts, matrices)
    constraints = _build_constraints(new_bones, ik, physics)
    _check_animations(project.skeleton["animations"], matrices)
    if hidden_parts is not None:
        unknown = [part for part in hidden_parts if part not in layout["order"]]
        if unknown:
            raise ValueError(f"hidden_parts are not in the art: {unknown}")
        layout["hidden"] = hidden_parts

    base = layout["base"]
    skins = {base: {}}
    index_of = {bone["name"]: index for index, bone in enumerate(new_bones)}
    for part in layout["order"]:
        spec = by_part[part]
        if spec.mesh_bones:
            skins[base][part] = _mesh_attachment(project, base, part, spec, matrices, segments, index_of)
        else:
            skins[base][part] = region_attachment(project, base, part, matrices[spec.bone])
    for skin, rects in layout["rects"].items():
        if skin == base:
            continue
        skins[skin] = {}
        for part in layout["order"]:
            if part not in rects:
                continue
            if by_part[part].mesh_bones and rects[part] != layout["rects"][base][part]:
                skins[skin][part] = _mesh_attachment(project, skin, part, by_part[part], matrices, segments, index_of)
            elif by_part[part].mesh_bones:
                width, height = picture_size(rects[part], layout["image_scale"])
                skins[skin][part] = {
                    "type": "linkedmesh", "path": f"{skin}/{part}", "skin": base, "source": part,
                    "width": width, "height": height,
                }
            else:
                skins[skin][part] = region_attachment(project, skin, part, matrices[by_part[part].bone])

    slots = []
    for part in layout["order"]:
        spec = by_part[part]
        slot = {"name": part, "bone": spec.bone or spec.mesh_bones[0]}
        slots.append(slot if part in layout["hidden"] else slot | {"attachment": part})
    project.skeleton |= {
        "bones": new_bones, "slots": slots, "constraints": constraints,
        "skins": [
            {"name": name, "attachments": {part: {part: item} for part, item in items.items()}}
            for name, items in skins.items()
        ],
    }
    project.save()


def _build_bones(project, specs):
    origin, scale = project.layout["origin"], project.layout["image_scale"]

    def to_root(x, y):
        return (x - origin[0]) * scale, (origin[1] - y) * scale

    bones = [project.skeleton["bones"][0]]
    matrices, segments = world_matrices(bones), {"root": ((0, 0), (0, 0))}
    for spec in specs:
        if spec.name in matrices:
            raise ValueError(f"Bone '{spec.name}' is listed twice")
        if spec.parent not in matrices:
            raise ValueError(f"Bone '{spec.name}' needs parent '{spec.parent}' to be listed before it")
        start = to_root(spec.x, spec.y)
        has_tip = spec.tip_x is not None and spec.tip_y is not None
        end = to_root(spec.tip_x, spec.tip_y) if has_tip else start
        length = math.dist(start, end)
        angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) if length else 0
        parent = matrices[spec.parent]
        x, y = to_local(parent, start)
        values = {
            "length": number(length), "rotation": number(normalize_degrees(angle - world_rotation(parent))),
            "x": number(x), "y": number(y),
        }
        scale_values = {key: v for key, v in (("scaleX", spec.scale_x), ("scaleY", spec.scale_y)) if v != 1}
        bones.append(
            {"name": spec.name, "parent": spec.parent} | {key: v for key, v in values.items() if v != 0} | scale_values
        )
        matrices = world_matrices(bones)
        segments[spec.name] = (start, end)
    return bones, matrices, segments


def _check_parts(order, specs, matrices):
    by_part = {spec.part: spec for spec in specs}
    unknown = [part for part in by_part if part not in order]
    missing = [part for part in order if part not in by_part]
    if unknown or missing:
        raise ValueError(f"Every part needs one entry. Not assigned: {missing}. Not in the art: {unknown}")
    for spec in specs:
        if bool(spec.bone) == bool(spec.mesh_bones):
            raise ValueError(f"Part '{spec.part}' needs either bone or mesh_bones")
        if spec.mesh_bones and not spec.mesh_spacing:
            raise ValueError(f"Part '{spec.part}' needs mesh_spacing")
        for bone in spec.mesh_bones or [spec.bone]:
            if bone not in matrices:
                raise ValueError(f"Part '{spec.part}' uses unknown bone '{bone}'")
    return by_part


def _build_constraints(bones, ik, physics):
    by_name = {bone["name"]: bone for bone in bones}
    constraints = []
    for spec in ik:
        _require_bones([*spec.bones, spec.target], by_name, spec.name)
        if len(spec.bones) not in (1, 2) or (
            len(spec.bones) == 2 and by_name[spec.bones[1]]["parent"] != spec.bones[0]
        ):
            raise ValueError(f"IK '{spec.name}' needs one bone, or two bones where the second is a child of the first")
        bend = len(spec.bones) == 1 or by_name[spec.bones[1]].get("rotation", 0) >= 0
        constraints.append({
            "type": "ik", "name": spec.name, "bones": spec.bones, "target": spec.target,
            "bendPositive": bend,
        })
    for spec in physics:
        _require_bones([spec.bone], by_name, spec.name)
        settings = spec.model_dump(exclude_none=True, exclude={"name", "bone"})
        constraints.append({"type": "physics", "name": spec.name, "bone": spec.bone, **settings})
    return constraints


def _require_bones(names, by_name, constraint):
    missing = [name for name in names if name not in by_name]
    if missing:
        raise ValueError(f"'{constraint}' uses unknown bones: {missing}")


def _check_animations(animations, matrices):
    lost = {name: sorted(set(animation.get("bones", {})) - set(matrices)) for name, animation in animations.items()}
    lost = {name: bones for name, bones in lost.items() if bones}
    if lost:
        raise ValueError(f"Animations still move bones that the new rig does not have: {lost}")


def _union_alpha(project, skin, part):
    rect = project.layout["rects"][skin][part]
    alphas = [
        np.asarray(Image.open(project.image_path(f"{other}/{part}")))[..., 3]
        for other, rects in project.layout["rects"].items()
        if rects.get(part) == rect
    ]
    return np.max(alphas, axis=0)


def _mesh_attachment(project, skin, part, spec, matrices, segments, index_of):
    layout = project.layout
    rect, scale = layout["rects"][skin][part], layout["image_scale"]
    width, height = picture_size(rect, scale)
    mesh = build_mesh(_union_alpha(project, skin, part), spec.mesh_spacing * scale)
    left = (rect[0] - layout["origin"][0]) * scale - BORDER
    top = (layout["origin"][1] - rect[1]) * scale + BORDER
    world = np.column_stack([left + mesh.points[:, 0], top - mesh.points[:, 1]])
    weights = bone_weights(world, [segments[name] for name in spec.mesh_bones])
    vertices = weighted_vertices(world, weights, spec.mesh_bones, matrices, index_of)
    return mesh_attachment(f"{skin}/{part}", mesh, vertices, (width, height))


def draw_rig(project):
    layout = project.layout
    scale = layout["image_scale"]
    size = (round(layout["size"][0] * scale), round(layout["size"][1] * scale))
    canvas = Image.new("RGBA", size, "white")
    for part in layout["order"]:
        if part in layout["hidden"]:
            continue
        rect = layout["rects"][layout["base"]][part]
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        corner = (round(rect[0] * scale) - BORDER, round(rect[1] * scale) - BORDER)
        layer.paste(Image.open(project.image_path(f"{layout['base']}/{part}")), corner)
        canvas = Image.alpha_composite(canvas, layer)
    canvas = Image.blend(Image.new("RGBA", size, "white"), canvas, 0.6)
    draw = ImageDraw.Draw(canvas)
    matrices = world_matrices(project.skeleton["bones"])
    for bone in project.skeleton["bones"]:
        ends = [matrices[bone["name"]] @ np.array([along, 0, 1]) for along in (0, bone.get("length", 0))]
        start, end = [(x + layout["origin"][0] * scale, layout["origin"][1] * scale - y) for x, y, _ in ends]
        draw.line([start, end], fill="red", width=3)
        draw.ellipse([start[0] - 5, start[1] - 5, start[0] + 5, start[1] + 5], fill="blue", outline="white")
        label = (start[0] + 7, start[1] - 6)
        draw.rectangle(draw.textbbox(label, bone["name"]), fill="white")
        draw.text(label, bone["name"], fill="black")
    return canvas.convert("RGB")
