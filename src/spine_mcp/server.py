import functools
import io
import subprocess
from typing import Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image as Picture
from PIL import ImageDraw
from pydantic import BaseModel, Field

from . import animate, export, live, pivot, render, rig, skins, spine_cli, window
from .project import Project, open_spine_file
from .psd_reader import PsdFile, flatten

GRID_STEP = 100
SHEET_COLUMNS = 5
SHEET_TILE = 260
SHEET_LABEL = 28
Ease = Literal["linear", "ease_in", "ease_out", "ease_in_out", "overshoot", "stepped"]

server = MCPServer(
    "spine",
    instructions=(
        "Turns layered PSD art into Spine projects. Order of work: inspect_psd, import_psd, set_rig, preview, "
        "show the rig picture to the person and wait for their OK, set_animation, preview, export_unity. "
        "Use add_skin for every further PSD tier or skin. Use open_project first for a file an artist already rigged. "
        "When the person wants to see an animation, use play_in_spine. "
        "Positions are PSD pixels: x to the right, y DOWN, as on the grid of inspect_psd. "
        "Movement in animations is right and UP. Degrees turn counter-clockwise. "
        "Every change also opens in the Spine window so the person can watch. "
        "Artist files are never changed: every save is a new numbered .spine file."
    ),
)


def _parts_sheet(parts):
    rows = -(-len(parts) // SHEET_COLUMNS)
    sheet = Picture.new("RGBA", (SHEET_COLUMNS * SHEET_TILE, rows * (SHEET_TILE + SHEET_LABEL)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, part in enumerate(parts.values()):
        left = index % SHEET_COLUMNS * SHEET_TILE
        top = index // SHEET_COLUMNS * (SHEET_TILE + SHEET_LABEL)
        x, y, width, height = part.rect
        draw.rectangle([left, top, left + SHEET_TILE - 1, top + SHEET_TILE + SHEET_LABEL - 1], outline="gray")
        draw.text((left + 4, top + 2), f"{part.name}{' (hidden)' if part.hidden else ''}", fill="black")
        draw.text((left + 4, top + 14), f"x {x} to {x + width}, y {y} to {y + height}", fill="blue")
        picture = part.image.copy()
        picture.thumbnail((SHEET_TILE - 8, SHEET_TILE - 8))
        sheet.alpha_composite(picture, (left + 4, top + SHEET_LABEL + 2))
    return sheet.convert("RGB")


def tool(**options):
    def register(function):
        @functools.wraps(function)
        def explain_errors(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except (ValueError, OSError, spine_cli.SpineError, subprocess.TimeoutExpired) as error:
                raise ToolError(str(error)) from error

        server.tool(**options)(explain_errors)
        return function

    return register


class Bone(BaseModel):
    name: str
    parent: str = Field("root", description="A bone listed earlier, or root")
    x: float = Field(description="Joint position, PSD pixels")
    y: float = Field(description="Joint position, PSD pixels, down")
    tip_x: float | None = Field(None, description="Where the bone points to. Needed for limbs, tails, IK and physics")
    tip_y: float | None = None
    scale_x: float = 1
    scale_y: float = 1


class PartBinding(BaseModel):
    part: str = Field(description="Part name from the PSD")
    bone: str | None = Field(None, description="Stiff part: the one bone that carries it")
    mesh_bones: list[str] | None = Field(None, description="Bending part: every bone that bends it")
    mesh_spacing: float | None = Field(
        None, ge=4, description="Bending part: distance between mesh points in PSD pixels")


class Ik(BaseModel):
    name: str
    bones: list[str] = Field(description="One bone, or a parent and its child, such as upper and lower leg")
    target: str = Field(description="Bone to follow. Place it at the tip of the last bone, outside the chain")


class Physics(BaseModel):
    name: str
    bone: str
    rotate: float | None = Field(None, description="0 to 1: how much the bone swings")
    inertia: float | None = None
    strength: float | None = None
    damping: float | None = None
    mass: float | None = None
    wind: float | None = None
    gravity: float | None = None
    mix: float | None = None


class RotateKey(BaseModel):
    time: float = Field(ge=0, description="Seconds")
    degrees: float = Field(description="Turn from the setup pose, counter-clockwise")
    ease: Ease = Field("linear", description="How it travels to the next key")


class MoveKey(BaseModel):
    time: float = Field(ge=0)
    right: float = Field(0, description="PSD pixels from the setup pose")
    up: float = Field(0, description="PSD pixels from the setup pose")
    ease: Ease = "linear"


class ScaleKey(BaseModel):
    time: float = Field(ge=0)
    x: float = Field(1, description="Along the bone, 1 is normal")
    y: float = Field(1, description="Across the bone, 1 is normal")
    ease: Ease = "linear"


class BoneMotion(BaseModel):
    bone: str
    rotate: list[RotateKey] = []
    move: list[MoveKey] = []
    scale: list[ScaleKey] = []


class PictureKey(BaseModel):
    time: float = Field(ge=0)
    picture: str | None = Field(description="Part to show, or null to hide")


class PictureSwap(BaseModel):
    slot: str
    keys: list[PictureKey] = Field(min_length=1)


class FadeKey(BaseModel):
    time: float = Field(ge=0)
    alpha: float = Field(ge=0, le=1)
    ease: Ease = "linear"


class Fade(BaseModel):
    slot: str
    keys: list[FadeKey] = Field(min_length=1)


class EventKey(BaseModel):
    time: float = Field(ge=0)
    name: str = Field(description="Any event name the game listens for")


class RequiredEvent(BaseModel):
    animation: str
    event: str


def _image(picture):
    buffer = io.BytesIO()
    picture.save(buffer, "PNG")
    return Image(data=buffer.getvalue(), format="png")


def _with_grid(picture):
    page = Picture.new("RGBA", picture.size, "white")
    page.alpha_composite(picture)
    draw = ImageDraw.Draw(page)
    for x in range(0, page.width, GRID_STEP):
        draw.line([(x, 0), (x, page.height)], fill=(0, 120, 255, 255))
        draw.text((x + 2, 2), str(x), fill="blue")
    for y in range(0, page.height, GRID_STEP):
        draw.line([(0, y), (page.width, y)], fill=(0, 120, 255, 255))
        draw.text((2, y + 2), str(y), fill="blue")
    return page.convert("RGB")


@tool(structured_output=False)
def inspect_psd(psd_path: str, tier: str | None = None) -> list:
    """List the tiers and parts of a PSD, show one tier on a pixel grid, and show every part by itself. Changes nothing.

    A tier is a group tagged [folder] or [skin]. [merge] flattens a group into one part. [ignore] skips a layer.
    When every tier sits in an [ignore] group they are all used; otherwise ignored tiers must be asked for by name.
    Hidden parts are imported too, but stay invisible until an animation shows them.
    """
    psd = PsdFile(psd_path)
    tier = tier or psd.default_tiers[0]
    parts = psd.read_parts(tier)
    return [
        {
            "size": psd.size, "tiers": psd.default_tiers,
            "tiers_set_to_ignore": [name for name in psd.tiers if name not in psd.default_tiers], "shown_tier": tier,
            "parts_back_to_front": [
                {"name": part.name, "x": part.rect[0], "y": part.rect[1], "width": part.rect[2],
                 "height": part.rect[3], "hidden": part.hidden, "warnings": part.warnings}
                for part in parts.values()
            ],
        },
        _image(_with_grid(flatten(parts, psd.size))),
        _image(_parts_sheet(parts)),
    ]


@tool()
def import_psd(
    psd_path: str, project_dir: str, name: str, tiers: list[str] | None = None, image_scale: float = 1,
    skeleton_scale: float = 1, origin_x: float | None = None, origin_y: float | None = None,
) -> dict:
    """Start a new project from a PSD. Every tier becomes a skin; the first tier is the base that gets rigged.

    project_dir must be new or empty. image_scale resizes the pictures. skeleton_scale shrinks the whole skeleton in
    game. The origin is the ground point in PSD pixels; by default the bottom centre of the base tier.
    Next step: set_rig.
    """
    if (origin_x is None) != (origin_y is None):
        raise ValueError("Give both origin_x and origin_y, or neither")
    origin = None if origin_x is None else [origin_x, origin_y]
    project, warnings = skins.import_psd(psd_path, project_dir, name, tiers, image_scale, skeleton_scale, origin)
    plain = [PartBinding(part=part, bone="root") for part in project.layout["order"]]
    rig.apply_rig(project, [], plain, [], [], None)
    return {
        "spine_window": live.show_after_change(project),
        "project_dir": str(project.folder), "skins": list(project.layout["rects"]),
        "parts_back_to_front": project.layout["order"], "hidden": project.layout["hidden"],
        "origin": project.layout["origin"], "warnings": warnings,
    }


@tool()
def open_project(spine_path: str, project_dir: str, skeleton: str | None = None) -> dict:
    """Copy an existing .spine file into a new project folder to add skins or animations. The original is untouched."""
    project, warnings = open_spine_file(spine_path, project_dir, skeleton)
    return describe_project(str(project.folder)) | {
        "spine_window": live.show_after_change(project), "warnings": warnings,
    }


@tool()
def describe_project(project_dir: str) -> dict:
    """List a project's bones, slots, skins, animations, events and constraints."""
    project = Project(project_dir)
    skeleton = project.skeleton
    return {
        "project_dir": str(project.folder), "name": project.name,
        "bones": [{"name": bone["name"], "parent": bone.get("parent")} for bone in skeleton["bones"]],
        "slots": [{"name": slot["name"], "bone": slot["bone"], "shows": slot.get("attachment")}
                  for slot in skeleton["slots"]],
        "skins": project.skin_names,
        "animations": {name: animate.duration(item) for name, item in skeleton["animations"].items()},
        "events": list(skeleton.get("events", {})),
        "constraints": [{"name": item["name"], "type": item["type"]} for item in skeleton.get("constraints", [])],
    }


@tool(structured_output=False)
def set_rig(
    project_dir: str, bones: list[Bone], parts: list[PartBinding], ik: list[Ik] = [], physics: list[Physics] = [],
    hidden_parts: list[str] | None = None,
) -> list:
    """Set all bones, bindings and constraints of a project made by import_psd, replacing its previous rig.

    Returns a picture with the bones drawn on the art: show it to the person and get their OK before animating.
    hidden_parts stay invisible until an animation shows them; by default the parts that are hidden in the PSD.
    Every part needs a binding. Use bone for stiff parts and mesh_bones for parts that bend.
    """
    project = Project(project_dir)
    rig.apply_rig(project, bones, parts, ik, physics, hidden_parts)
    return [{"bones": project.bone_names, "skins": project.skin_names,
             "spine_window": live.show_after_change(project)},
            _image(rig.draw_rig(project))]


@tool(structured_output=False)
def move_pivot(project_dir: str, right: float, up: float) -> list:
    """Move the pivot, the point of the monster that the game places on the battlefield. Rig, animations and skins stay.

    right and up are PSD pixels as seen on screen; negative values go left and down. The art shifts the other way in the
    game: pivot to the left means the monster stands further right.
    """
    project = Project(project_dir)
    warnings = pivot.move_pivot(project, right, up)
    result = {"moved_right": right, "moved_up": up, "pivot_in_psd": project.layout["origin"],
              "spine_window": live.show_after_change(project), "warnings": warnings}
    return [result] if project.layout["origin"] is None else [result, _image(rig.draw_rig(project))]


@tool()
def set_size(project_dir: str, skeleton_scale: float) -> dict:
    """Set how big the whole monster is in the game. Rig, animations and skins stay as they are.

    To match a monster that is already in the game, compare the same part in both exports.
    """
    project = Project(project_dir)
    if skeleton_scale <= 0:
        raise ValueError("skeleton_scale must be above 0")
    before = project.skeleton["bones"][0].get("scaleX", 1)
    project.skeleton["bones"][0] |= {"scaleX": skeleton_scale, "scaleY": skeleton_scale}
    project.save()
    return {"before": before, "now": skeleton_scale, "spine_window": live.show_after_change(project)}


@tool()
def add_skin(
    project_dir: str, psd_path: str, tier: str, skin_name: str, base_skin: str | None = None, replace: bool = False,
) -> dict:
    """Add a PSD tier as a new skin on an existing rig, matching layers to parts by name.

    base_skin is the skin it is matched against, by default the first one. A part that does not fit the base mesh gets its own mesh on the same bones.
    Reports missing and extra parts.
    """
    project = Project(project_dir)
    matched, warnings = skins.add_skin(project, psd_path, tier, skin_name, base_skin, replace)
    return {"skin": skin_name, "matched_parts": matched,
            "spine_window": live.show_after_change(project, skin_name), "warnings": warnings}


@tool()
def set_animation(
    project_dir: str, name: str, bones: list[BoneMotion] = [], pictures: list[PictureSwap] = [],
    fades: list[Fade] = [], events: list[EventKey] = [],
) -> dict:
    """Create or replace one animation. Event names are free to choose.

    For limbs with IK, move or rotate the IK target bone. For a loop, end every bone where it starts.
    """
    project = Project(project_dir)
    replaced, warnings = animate.set_animation(project, name, bones, pictures, fades, events)
    return {"animation": name, "replaced": replaced, "seconds": animate.duration(project.skeleton["animations"][name]),
            "spine_window": live.show_after_change(project), "warnings": warnings}


@tool(structured_output=False)
def preview(
    project_dir: str, skin: str, animation: str | None = None, frames: int = 8, show_bones: bool = False,
) -> list:
    """Render a skin with the real Spine editor as a sheet of frames. Without an animation it shows the setup pose."""
    project = Project(project_dir)
    pictures, warnings = render.render_frames(project, skin, animation, frames, show_bones)
    return [{"frames": len(pictures), "warnings": warnings}, _image(render.contact_sheet(pictures))]


@tool()
def show_in_spine(project_dir: str, skin: str) -> dict:
    """Open the project in the Spine window with one skin switched on, for the person to look at.

    This is a throwaway copy named <name>_live_<number>.spine: edits made in it do not reach the project.
    """
    return {"spine_window": live.show(Project(project_dir), skin)}


@tool(structured_output=False)
def play_in_spine(project_dir: str, skin: str, animation: str) -> list:
    """Play one animation in a loop in the Spine window, for the person to watch. Their mouse and keyboard stay free.

    Opens a throwaway copy that holds only this animation, and checks that the picture really moves.
    """
    playing = live.play(Project(project_dir), skin, animation)
    return [{"spine_window": playing}, _image(window.capture()[1])]


@tool(structured_output=False)
def look_at_spine() -> list:
    """Take a picture of the Spine window only, to check what the person sees or why it stopped responding."""
    title, picture = window.capture()
    return [{"title": title}, _image(picture)]


@tool()
def save_spine(project_dir: str) -> dict:
    """Write the project to a new numbered .spine file that an artist can open in the Spine editor."""
    path, warnings = Project(project_dir).save_spine()
    return {"spine_file": str(path), "warnings": warnings}


@tool()
def export_unity(
    project_dir: str, output_dir: str, required_bones: list[str], required_animations: list[str],
    required_events: list[RequiredEvent],
    atlas_name: str, data_version: str,
) -> dict:
    """Check the project, then export skeleton JSON, atlas and texture pages for Unity into a new folder.

    required_bones are bones the game looks up by name, such as a shadow bone that carries the ground shadow. Ask the
    person which ones their game needs; the list may be empty.
    atlas_name names the atlas and its pages, such as hero_001.
    data_version is the Spine version of the game's runtime, such as 4.2.43; it may be older than the editor.
    Nothing is exported while a required bone, a required animation, a required event, a skin part or a picture is missing.
    """
    project = Project(project_dir)
    problems = export.check_project(project, required_bones, required_animations, required_events)
    if problems:
        return {"exported": False, "problems": problems}
    spine_file, files, warnings = export.export_unity(project, output_dir, atlas_name, data_version)
    return {"exported": True, "editor_version": spine_cli.spine_version(), "data_version": data_version,
            "spine_file": str(spine_file),
            "files": files, "warnings": warnings}


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
