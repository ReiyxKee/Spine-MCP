import copy
import math
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from . import spine_cli
from .animate import duration

POSE = "setup pose"
LABEL_HEIGHT = 16
MAX_SHEET_WIDTH = 1600


def render_frames(project, skin, animation, frames, show_bones):
    project.skin(skin)
    skeleton = copy.deepcopy(project.skeleton)
    if animation is None:
        animation, frames = POSE, 1
        skeleton["animations"][POSE] = {}
    if animation not in skeleton["animations"]:
        raise ValueError(f"Animation '{animation}' does not exist. Animations: {list(skeleton['animations'])}")
    length = duration(skeleton["animations"][animation])
    fps = max(1, math.ceil(frames / length)) if length else 1
    settings = {
        "class": "export-png", "exportType": "animation", "skeletonType": "single", "skeleton": project.name,
        "animationType": "single", "animation": animation, "skinType": "single", "skin": skin, "maxBounds": False,
        "renderImages": True, "renderBones": show_bones, "renderOthers": False, "scale": 100, "fitWidth": 0,
        "fitHeight": 0, "enlarge": False, "background": None, "fps": fps, "lastFrame": True, "cropWidth": 0,
        "cropHeight": 0, "rangeStart": -1, "rangeEnd": -1, "packAtlas": None, "compression": 6,
    }
    with tempfile.TemporaryDirectory() as folder:
        export_warnings, import_warnings = project.with_temporary_spine(
            skeleton, lambda path: spine_cli.export_with_settings(path, folder, settings))
        files = sorted(Path(folder).glob("*.png"), key=lambda path: int(re.search(r"(\d+)$", path.stem)[1]))
        if not files:
            raise spine_cli.SpineError("Spine rendered no pictures")
        images = [Image.open(path).convert("RGBA") for path in files]
    return [(index / fps, image) for index, image in enumerate(images)], import_warnings + export_warnings


def contact_sheet(frames):
    width = max(image.width for _, image in frames)
    height = max(image.height for _, image in frames) + LABEL_HEIGHT
    columns = min(len(frames), max(1, MAX_SHEET_WIDTH // width))
    rows = math.ceil(len(frames) / columns)
    sheet = Image.new("RGB", (columns * width, rows * height), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (time, image) in enumerate(frames):
        left, top = index % columns * width, index // columns * height
        draw.text((left + 4, top + 2), f"{time:.2f}s", fill="black")
        sheet.paste(image, (left, top + LABEL_HEIGHT), image)
    return sheet
