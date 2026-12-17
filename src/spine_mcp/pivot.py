from .geometry import number


def move_pivot(project, right, up):
    scale = project.layout["image_scale"]
    skeleton = project.skeleton
    root = skeleton["bones"][0]["name"]
    shift = (-right * scale, -up * scale)
    for bone in skeleton["bones"][1:]:
        if bone["parent"] == root:
            _shift_position(bone, shift)
    root_slots = {slot["name"] for slot in skeleton["slots"] if slot["bone"] == root}
    for skin in skeleton["skins"]:
        for slot, attachments in skin["attachments"].items():
            for attachment in attachments.values():
                _shift_attachment(attachment, slot in root_slots, shift)
    if project.layout["origin"] is not None:
        x, y = project.layout["origin"]
        project.layout["origin"] = [number(x + right), number(y - up)]
    project.save()
    return [
        f"'{name}' turns or scales the root, so it now does that around the new pivot: check it with preview"
        for name, animation in skeleton["animations"].items()
        if set(animation.get("bones", {}).get(root, {})) - {"translate", "translatex", "translatey"}
    ]


def _shift_position(item, shift):
    item["x"] = number(item.get("x", 0) + shift[0])
    item["y"] = number(item.get("y", 0) + shift[1])


def _shift_attachment(attachment, on_root, shift):
    if attachment.get("type") == "linkedmesh":
        return
    vertices = attachment.get("vertices")
    if vertices is None:
        if on_root:
            _shift_position(attachment, shift)
        return
    corners = len(attachment["uvs"]) // 2 if "uvs" in attachment else attachment["vertexCount"]
    if len(vertices) == corners * 2:
        if on_root:
            for index, value in enumerate(vertices):
                vertices[index] = number(value + shift[index % 2])
        return
    position = 0
    while position < len(vertices):
        count = vertices[position]
        for start in range(position + 1, position + 1 + count * 4, 4):
            if vertices[start] == 0:
                vertices[start + 1] = number(vertices[start + 1] + shift[0])
                vertices[start + 2] = number(vertices[start + 2] + shift[1])
        position += 1 + count * 4
