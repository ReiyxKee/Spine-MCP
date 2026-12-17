import numpy as np

from .geometry import number, world_matrices

EASES = {
    "linear": None,
    "ease_in": (0.42, 0, 1, 1),
    "ease_out": (0, 0, 0.58, 1),
    "ease_in_out": (0.42, 0, 0.58, 1),
    "overshoot": (0.34, 1.56, 0.64, 1),
}


def set_animation(project, name, bones, pictures, fades, events):
    skeleton = project.skeleton
    _check_names(project, bones, pictures, fades)
    animation, warnings = {}, []
    if bones:
        animation["bones"] = {}
        matrices = world_matrices(skeleton["bones"]) if any(item.move for item in bones) else {}
        parents = {bone["name"]: bone.get("parent") for bone in skeleton["bones"]}
        for item in bones:
            timelines = {}
            if item.rotate:
                timelines["rotate"] = _timeline(item.rotate, ("value",), lambda key: (key.degrees,), 0)
            if item.move:
                if parents[item.bone] is None:
                    raise ValueError("The root bone cannot be moved; move one of its children")
                timelines["translate"] = _move_timeline(project, item, matrices[parents[item.bone]])
            if item.scale:
                timelines["scale"] = _timeline(item.scale, ("x", "y"), lambda key: (key.x, key.y), 1)
            for kind, keys in timelines.items():
                if _values(keys[0]) != _values(keys[-1]):
                    warnings.append(f"{item.bone} {kind} does not end where it starts, so a loop would jump")
            animation["bones"][item.bone] = timelines
    slots = {}
    for item in pictures:
        slots.setdefault(item.slot, {})["attachment"] = [
            {"time": number(key.time), "name": key.picture} for key in _in_order(item.keys)
        ]
    for item in fades:
        slots.setdefault(item.slot, {})["alpha"] = _timeline(item.keys, ("value",), lambda key: (key.alpha,), None)
    if slots:
        animation["slots"] = slots
    if events:
        animation["events"] = [{"time": number(key.time), "name": key.name} for key in _in_order(events)]
        declared = skeleton.setdefault("events", {})
        for key in events:
            declared.setdefault(key.name, {})
    replaced = name in skeleton["animations"]
    skeleton["animations"][name] = animation
    project.save()
    return replaced, warnings


def _move_timeline(project, item, parent_matrix):
    to_parent = np.linalg.inv(parent_matrix[:2, :2]) * project.layout["image_scale"]
    return _timeline(item.move, ("x", "y"), lambda key: tuple(to_parent @ (key.right, key.up)), 0)


def _values(key):
    return {name: value for name, value in key.items() if name not in ("time", "curve")}


def _in_order(keys):
    times = [key.time for key in keys]
    if times != sorted(set(times)):
        raise ValueError(f"Key times must go up without repeats: {times}")
    return keys


def _timeline(keys, fields, read, neutral):
    _in_order(keys)
    values = [read(key) for key in keys]
    result = []
    for index, key in enumerate(keys):
        entry = {"time": number(key.time)}
        entry |= {
            field: number(value) for field, value in zip(fields, values[index]) if neutral is None or value != neutral
        }
        if index < len(keys) - 1:
            curve = _curve(key.ease, key.time, keys[index + 1].time, values[index], values[index + 1])
            if curve:
                entry["curve"] = curve
        result.append(entry)
    return result


def _curve(ease, start, end, values, next_values):
    if ease == "stepped":
        return "stepped"
    if EASES[ease] is None:
        return None
    x1, y1, x2, y2 = EASES[ease]
    span = end - start
    curve = []
    for value, following in zip(values, next_values):
        change = following - value
        curve += [start + span * x1, value + change * y1, start + span * x2, value + change * y2]
    return [number(item) for item in curve]


def _check_names(project, bones, pictures, fades):
    skeleton = project.skeleton
    unknown = [item.bone for item in bones if item.bone not in project.bone_names]
    if unknown:
        raise ValueError(f"Unknown bones: {unknown}. Bones: {project.bone_names}")
    slot_names = [slot["name"] for slot in skeleton["slots"]]
    unknown = [item.slot for item in [*pictures, *fades] if item.slot not in slot_names]
    if unknown:
        raise ValueError(f"Unknown slots: {unknown}. Slots: {slot_names}")
    for item in pictures:
        available = {name for skin in skeleton["skins"] for name in skin["attachments"].get(item.slot, {})}
        wrong = [key.picture for key in item.keys if key.picture is not None and key.picture not in available]
        if wrong:
            raise ValueError(f"Slot '{item.slot}' has no picture {wrong}. Pictures: {sorted(available)}")


def duration(animation):
    if isinstance(animation, dict):
        own = animation.get("time", 0)
        return max([own if isinstance(own, (int, float)) else 0, *(duration(value) for value in animation.values())])
    if isinstance(animation, list):
        return max((duration(value) for value in animation), default=0)
    return 0
