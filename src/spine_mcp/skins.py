from statistics import median

import numpy as np
from PIL import Image

from .attachments import inherit_mesh, source_mesh, uncovered_pixels
from .geometry import number, rotate, to_local, world_rotation
from .project import Project
from .psd_reader import PsdFile

BORDER = 1
PICTURE_TYPES = ("region", "mesh", "linkedmesh")


def import_psd(psd_path, folder, name, tiers, image_scale, skeleton_scale, origin):
    psd = PsdFile(psd_path)
    tiers = tiers or psd.default_tiers
    parts_by_tier = {tier: psd.read_parts(tier) for tier in tiers}
    base = tiers[0]
    rects = {tier: {} for tier in tiers}
    for part in {part for parts in parts_by_tier.values() for part in parts}:
        shared = _union([parts[part].rect for parts in parts_by_tier.values() if part in parts])
        for tier, parts in parts_by_tier.items():
            if part in parts:
                rects[tier][part] = list(shared)
    if origin is None:
        left, _, width, bottom = _bounds(rects[base].values())
        origin = [left + width / 2, bottom]
    base_parts = parts_by_tier[base]
    layout = {
        "name": name, "psd": str(psd.path.resolve()), "image_scale": image_scale, "origin": list(origin),
        "size": list(psd.size), "base": base, "order": list(base_parts),
        "hidden": [part for part in base_parts if base_parts[part].hidden], "rects": rects,
    }
    root = {"name": "root"}
    if skeleton_scale != 1:
        root |= {"scaleX": skeleton_scale, "scaleY": skeleton_scale}
    skeleton = {
        "skeleton": {"images": "./image/"}, "bones": [root], "slots": [], "skins": [], "events": {}, "animations": {},
    }
    project = Project.create(folder, skeleton, layout)
    for tier, parts in parts_by_tier.items():
        for part in parts.values():
            write_picture(project, tier, part.name, part.image, part.rect, rects[tier][part.name])
    warnings = [warning for tier, parts in parts_by_tier.items() for warning in compare_tier(tier, parts, base_parts)]
    return project, warnings


def compare_tier(tier, parts, base_parts):
    warnings = [f"{tier}/{part.name} {warning}" for part in parts.values() for warning in part.warnings]
    missing = [name for name in base_parts if name not in parts]
    extra = [name for name in parts if name not in base_parts]
    if missing:
        warnings.append(f"{tier} is missing parts: {missing}")
    if extra:
        warnings.append(f"{tier} has extra parts that are not used: {extra}")
    shared = [name for name in base_parts if name in parts]
    if shared != [name for name in parts if name in base_parts]:
        warnings.append(f"{tier} has a different layer order; the first tier's order is used")
    return warnings


def _bounds(rects):
    rects = list(rects)
    left = min(rect[0] for rect in rects)
    top = min(rect[1] for rect in rects)
    right = max(rect[0] + rect[2] for rect in rects)
    bottom = max(rect[1] + rect[3] for rect in rects)
    return left, top, right - left, bottom


def _union(rects):
    left, top, width, bottom = _bounds(rects)
    return left, top, width, bottom - top


def picture_size(rect, scale):
    return max(1, round(rect[2] * scale)) + BORDER * 2, max(1, round(rect[3] * scale)) + BORDER * 2


def write_picture(project, skin, part, image, rect, canvas_rect):
    canvas = Image.new("RGBA", (canvas_rect[2], canvas_rect[3]), (0, 0, 0, 0))
    canvas.paste(image, (rect[0] - canvas_rect[0], rect[1] - canvas_rect[1]))
    lost = _opaque(image) - _opaque(canvas)
    width, height = picture_size(canvas_rect, project.layout["image_scale"])
    inner = (width - BORDER * 2, height - BORDER * 2)
    if canvas.size != inner:
        canvas = canvas.resize(inner, Image.Resampling.LANCZOS)
    bordered = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bordered.paste(canvas, (BORDER, BORDER))
    target = project.image_path(f"{skin}/{part}")
    target.parent.mkdir(parents=True, exist_ok=True)
    bordered.save(target)
    return lost


def _opaque(image):
    return int((np.asarray(image)[..., 3] > 8).sum())


def rect_center(project, rect):
    origin, scale = project.layout["origin"], project.layout["image_scale"]
    return (rect[0] + rect[2] / 2 - origin[0]) * scale, (origin[1] - rect[1] - rect[3] / 2) * scale


def region_attachment(project, skin, part, matrix):
    rect = project.layout["rects"][skin][part]
    x, y = to_local(matrix, rect_center(project, rect))
    width, height = picture_size(rect, project.layout["image_scale"])
    attachment = {"path": f"{skin}/{part}", "x": number(x), "y": number(y), "width": width, "height": height}
    rotation = number(-world_rotation(matrix))
    return attachment | ({"rotation": rotation} if rotation else {})


def add_skin(project, psd_path, tier, skin_name, base_skin, replace):
    psd = PsdFile(psd_path)
    parts = psd.read_parts(tier)
    base_skin = base_skin or project.skin_names[0]
    base = project.skin(base_skin)
    if skin_name == base_skin:
        raise ValueError("The new skin cannot replace the base skin it is matched against")
    if skin_name in project.skin_names and not replace:
        raise ValueError(f"Skin '{skin_name}' already exists. Pass replace=true to replace it")
    expected = [name for _, name, item in _attachments(base) if item.get("type", "region") in PICTURE_TYPES]
    if not set(expected) & set(parts):
        raise ValueError(f"No layer in '{tier}' matches a part of '{base_skin}'. Expected names: {sorted(expected)}")
    base_rects = _base_rects(project, psd, base_skin, base)
    warnings = [f"{part.name} {warning}" for part in parts.values() for warning in part.warnings]
    attachments, rects = {}, {}
    for slot, name, attachment in _attachments(base):
        if attachment.get("type", "region") not in PICTURE_TYPES:
            attachments.setdefault(slot, {})[name] = dict(attachment)
            continue
        if name not in parts:
            warnings.append(f"missing part '{name}': it will be invisible in this skin")
            continue
        part = parts[name]
        base_rect = base_rects.get(name) or _centered_rect(project, part.rect, attachment)
        if name not in base_rects:
            warnings.append(f"'{name}' has no position to compare with, so it was centred on the base picture")
        new, rect, lost = _skin_attachment(project, skin_name, base_skin, slot, part, attachment, base_rect)
        if lost:
            warnings.append(
                f"'{name}' does not fit the base skin's mesh and {lost} pixels were cut off, "
                "because animations bend that mesh point by point"
            )
        attachments.setdefault(slot, {})[name] = new
        rects[name] = list(rect)
    extra = [name for name in parts if name not in expected]
    if extra:
        warnings.append(f"extra parts that are not in the rig were skipped: {extra}")
    skin = {"name": skin_name, "attachments": attachments}
    existing = project.skin_names
    if skin_name in existing:
        project.skeleton["skins"][existing.index(skin_name)] = skin
    else:
        project.skeleton["skins"].append(skin)
    project.layout["rects"][skin_name] = rects
    project.save()
    return sorted(rects), warnings


def _attachments(skin):
    for slot, attachments in skin["attachments"].items():
        for name, attachment in attachments.items():
            yield slot, name, attachment


def _base_rects(project, psd, base_skin, base):
    if base_skin in project.layout["rects"]:
        return project.layout["rects"][base_skin]
    if base_skin not in psd.tiers:
        return {}
    rects = {name: part.rect for name, part in psd.read_parts(base_skin).items()}
    ratios = [
        (attachment["width"] - BORDER * 2) / rects[name][2]
        for _, name, attachment in _attachments(base)
        if name in rects and attachment.get("width")
    ]
    if ratios:
        project.layout["image_scale"] = round(median(ratios), 2)
    return rects


def _centered_rect(project, rect, attachment):
    scale = project.layout["image_scale"]
    width = round((attachment["width"] - BORDER * 2) / scale)
    height = round((attachment["height"] - BORDER * 2) / scale)
    return rect[0] + (rect[2] - width) // 2, rect[1] + (rect[3] - height) // 2, width, height


def _skin_attachment(project, skin_name, base_skin, slot, part, attachment, base_rect):
    scale = project.layout["image_scale"]
    path = f"{skin_name}/{part.name}"
    if attachment.get("type", "region") == "region":
        write_picture(project, skin_name, part.name, part.image, part.rect, part.rect)
        right = (part.rect[0] + part.rect[2] / 2 - base_rect[0] - base_rect[2] / 2) * scale
        up = (base_rect[1] + base_rect[3] / 2 - part.rect[1] - part.rect[3] / 2) * scale
        x, y = rotate(
            right * attachment.get("scaleX", 1), up * attachment.get("scaleY", 1), attachment.get("rotation", 0)
        )
        width, height = picture_size(part.rect, scale)
        return attachment | {
            "path": path, "width": width, "height": height,
            "x": number(attachment.get("x", 0) + x), "y": number(attachment.get("y", 0) + y),
        }, part.rect, 0
    lost = write_picture(project, skin_name, part.name, part.image, part.rect, base_rect)
    source = source_mesh(project, slot, attachment)
    lost += uncovered_pixels(source, _alpha(project, path))
    if lost and not _has_deform_keys(project, slot):
        write_picture(project, skin_name, part.name, part.image, part.rect, part.rect)
        offset = [(part.rect[axis] - base_rect[axis]) * scale for axis in (0, 1)]
        bones = project.skeleton["bones"]
        return inherit_mesh(bones, source, path, _alpha(project, path), offset), part.rect, 0
    linked = attachment.get("type") == "linkedmesh"
    return {
        "type": "linkedmesh", "path": path,
        "skin": attachment.get("skin", base_skin) if linked else base_skin,
        "source": attachment["source"] if linked else part.name,
        "width": attachment["width"], "height": attachment["height"],
    }, base_rect, lost


def _alpha(project, path):
    return np.asarray(Image.open(project.image_path(path)))[..., 3]


def _has_deform_keys(project, slot):
    return any(
        "deform" in timelines
        for animation in project.skeleton["animations"].values()
        for slots in animation.get("attachments", {}).values()
        for timelines in slots.get(slot, {}).values()
    )
