import json
import re
import shutil
import tempfile
from pathlib import Path

from . import spine_cli

SKELETON_FILE = "skeleton.json"
LAYOUT_FILE = "layout.json"
VERSION = re.compile(r"_v(\d+)\.spine$")


class Project:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        if not (self.folder / SKELETON_FILE).is_file():
            raise FileNotFoundError(f"No Spine MCP project in {self.folder}. Use import_psd or open_project first")
        self.skeleton = json.loads((self.folder / SKELETON_FILE).read_text(encoding="utf-8"))
        self.layout = json.loads((self.folder / LAYOUT_FILE).read_text(encoding="utf-8"))

    @classmethod
    def create(cls, folder, skeleton, layout):
        folder = Path(folder).resolve()
        if folder.exists() and any(folder.iterdir()):
            raise FileExistsError(f"{folder} is not empty. Choose a new project folder")
        folder.mkdir(parents=True, exist_ok=True)
        cls._write(folder, skeleton, layout)
        return cls(folder)

    @staticmethod
    def _write(folder, skeleton, layout):
        (folder / SKELETON_FILE).write_text(json.dumps(skeleton, indent=1), encoding="utf-8")
        (folder / LAYOUT_FILE).write_text(json.dumps(layout, indent=1), encoding="utf-8")

    def save(self):
        self._write(self.folder, self.skeleton, self.layout)

    @property
    def name(self):
        return self.layout["name"]

    @property
    def image_root(self):
        return (self.folder / self.skeleton["skeleton"]["images"]).resolve()

    @property
    def bone_names(self):
        return [bone["name"] for bone in self.skeleton["bones"]]

    @property
    def skin_names(self):
        return [skin["name"] for skin in self.skeleton["skins"]]

    def skin(self, name):
        for skin in self.skeleton["skins"]:
            if skin["name"] == name:
                return skin
        raise ValueError(f"Skin '{name}' does not exist. Skins: {self.skin_names}")

    def image_path(self, attachment_path):
        return self.image_root / f"{attachment_path}.png"

    def save_spine(self):
        versions = [int(match[1]) for path in self.folder.glob("*.spine") if (match := VERSION.search(path.name))]
        target = self.folder / f"{self.name}_v{max(versions, default=0) + 1:03d}.spine"
        warnings = self._write_spine(target, self.skeleton)
        return target, warnings

    def write_live_copy(self, skeleton):
        older = list(self.folder.glob(f"{self.name}_live_*.spine"))
        latest = max((int(path.stem.rpartition("_")[2]) for path in older), default=0)
        target = self.folder / f"{self.name}_live_{latest + 1}.spine"
        self._write_spine(target, skeleton)
        return target, older

    def with_temporary_spine(self, skeleton, action):
        target = self.folder / "_preview.spine"
        target.unlink(missing_ok=True)
        try:
            warnings = self._write_spine(target, skeleton)
            return action(target), warnings
        finally:
            target.unlink(missing_ok=True)

    def _write_spine(self, target, skeleton):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / f"{self.name}.json"
            header = skeleton["skeleton"] | {"spine": spine_cli.spine_version()}
            source.write_text(json.dumps(skeleton | {"skeleton": header}), encoding="utf-8")
            warnings = spine_cli.import_skeleton(source, target, self.name)
        if not target.is_file():
            raise spine_cli.SpineError(f"Spine did not write {target}")
        return warnings


def open_spine_file(spine_path, folder, skeleton_name=None):
    spine_path = Path(spine_path).resolve()
    if not spine_path.is_file():
        raise FileNotFoundError(f"Spine file not found: {spine_path}")
    with tempfile.TemporaryDirectory() as temporary:
        warnings = spine_cli.export_default_json(spine_path, temporary)
        exported = {path.stem: path for path in Path(temporary).glob("*.json")}
        if skeleton_name is None and len(exported) == 1:
            skeleton_name = next(iter(exported))
        if skeleton_name not in exported:
            raise ValueError(f"Choose one skeleton from this file: {sorted(exported)}")
        skeleton = json.loads(exported[skeleton_name].read_text(encoding="utf-8"))
    source_images = (spine_path.parent / skeleton["skeleton"].get("images", "")).resolve()
    skeleton["skeleton"]["images"] = "./image/"
    skeleton.setdefault("animations", {})
    layout = {"name": skeleton_name, "psd": None, "image_scale": 1, "origin": None, "size": None, "rects": {}}
    project = Project.create(folder, skeleton, layout)
    for path in sorted(attachment_images(skeleton)):
        source = source_images / f"{path}.png"
        if source.is_file():
            target = project.image_path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        else:
            warnings.append(f"Picture missing: {source}")
    available = {
        (slot, name)
        for skin in skeleton["skins"]
        for slot, attachments in skin["attachments"].items()
        for name in attachments
    }
    for slot in skeleton["slots"]:
        if slot.get("attachment") and (slot["name"], slot["attachment"]) not in available:
            warnings.append(
                f"'{slot['attachment']}' is marked not-for-export in the original file, so it is missing from this copy"
            )
    return project, warnings


def attachment_images(skeleton):
    for skin in skeleton["skins"]:
        for attachments in skin["attachments"].values():
            for name, attachment in attachments.items():
                if attachment.get("type", "region") in ("region", "mesh", "linkedmesh"):
                    yield attachment.get("path", attachment.get("name", name))
