import json
import re
from importlib import resources
from pathlib import Path

from . import spine_cli
from .project import attachment_images


def check_project(project, required_bones, required_animations, required_events):
    skeleton, problems = project.skeleton, []
    animations = skeleton["animations"]
    lost_bones = [name for name in required_bones if name not in project.bone_names]
    if lost_bones:
        problems.append(f"Missing bones: {lost_bones}")
    missing = [name for name in required_animations if name not in animations]
    if missing:
        problems.append(f"Missing animations: {missing}")
    for item in required_events:
        fired = [key["name"] for key in animations.get(item.animation, {}).get("events", [])]
        if item.event not in fired:
            problems.append(f"Animation '{item.animation}' does not fire the event '{item.event}'")
    if not skeleton["skins"]:
        return [*problems, "There is no rig yet. Use set_rig first"]
    expected = {slot: set(names) for slot, names in skeleton["skins"][0]["attachments"].items()}
    for skin in skeleton["skins"][1:]:
        gaps = [name for slot, names in expected.items() for name in names - set(skin["attachments"].get(slot, {}))]
        if gaps:
            problems.append(f"Skin '{skin['name']}' is missing parts: {sorted(gaps)}")
    lost = sorted(path for path in set(attachment_images(skeleton)) if not project.image_path(path).is_file())
    if lost:
        problems.append(f"Missing picture files: {lost}")
    return problems


def export_unity(project, output_dir, atlas_name, data_version):
    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"{output_dir} is not empty. Choose a new export folder")
    pack = json.loads(resources.files("spine_mcp").joinpath("pack_settings.json").read_text(encoding="utf-8"))
    pack["scale"] = [project.skeleton["bones"][0].get("scaleX", 1)]
    settings = {
        "class": "export-json", "extension": ".json", "format": "JSON", "prettyPrint": False, "nonessential": False,
        "cleanUp": False, "packAtlas": pack, "packSource": "imagefolders", "packTarget": "perskeleton",
        "warnings": True, "open": False,
        "version": ".".join(data_version.split(".")[:2]),
    }
    spine_file, warnings = project.save_spine()
    warnings += spine_cli.export_with_settings(spine_file, output_dir, settings)
    files = sorted(path.name for path in output_dir.iterdir())
    if f"{project.name}.json" not in files or not any(name.endswith(".atlas.txt") for name in files):
        raise spine_cli.SpineError(f"Spine's export is incomplete: {files}")
    _label_version(output_dir / f"{project.name}.json", data_version)
    files = _name_atlas(output_dir, project.name, atlas_name)
    return spine_file, files, warnings


def _name_atlas(folder, name, atlas_name):
    atlas = folder / f"{name}.atlas.txt"
    text = atlas.read_text(encoding="utf-8")
    for page in sorted(folder.glob("*.png")):
        new_name = atlas_name + page.name.removeprefix(name)
        text = re.sub(rf"^{re.escape(page.name)}$", new_name, text, flags=re.MULTILINE)
        page.rename(folder / new_name)
    atlas.write_text(text, encoding="utf-8", newline="\n")
    atlas.rename(folder / f"{atlas_name}.atlas.txt")
    return sorted(path.name for path in folder.iterdir())


def _label_version(path, data_version):
    data = json.loads(path.read_text(encoding="utf-8"))
    data["skeleton"]["spine"] = data_version
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
