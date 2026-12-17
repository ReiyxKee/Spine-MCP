import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.adjustments import AdjustmentLayer

TAG = re.compile(r"\[([^\]]+)\]")
HANDLED_TAGS = {"folder", "skin", "merge", "ignore"}


@dataclass
class Part:
    name: str
    rect: tuple
    image: Image.Image
    hidden: bool
    warnings: list = field(default_factory=list)


@dataclass
class Tier:
    name: str
    layer: object
    ignored: int


def clean_name(name):
    return TAG.sub("", name).strip()


def tags_of(name):
    return {tag.strip().lower() for tag in TAG.findall(name)}


class PsdFile:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"PSD not found: {self.path}")
        self.psd = PSDImage.open(self.path)
        self.size = (self.psd.width, self.psd.height)
        self._shown = [(layer, layer.visible) for layer in self.psd.descendants()]
        found = self._find_tiers(self.psd, 0)
        self.tiers = self._least_ignored(found) or {self.path.stem: Tier(self.path.stem, self.psd, 0)}
        shallowest = min(tier.ignored for tier in self.tiers.values())
        self.default_tiers = [name for name, tier in self.tiers.items() if tier.ignored == shallowest]

    def _find_tiers(self, parent, ignored):
        found = []
        for layer in parent:
            if not layer.is_group():
                continue
            tags = tags_of(layer.name)
            depth = ignored + ("ignore" in tags)
            if tags & {"folder", "skin"}:
                found.append(Tier(clean_name(layer.name), layer, depth))
            elif "merge" not in tags:
                found.extend(self._find_tiers(layer, depth))
        return found

    def _least_ignored(self, found):
        tiers = {}
        for tier in found:
            current = tiers.get(tier.name)
            if current and current.ignored == tier.ignored:
                raise ValueError(f"Two tier groups share the name '{tier.name}'")
            if current is None or tier.ignored < current.ignored:
                tiers[tier.name] = tier
        return {tier.name: tier for tier in found if tiers[tier.name] is tier}

    def tier(self, name):
        if name not in self.tiers:
            raise ValueError(f"Tier '{name}' is not in the PSD. Tiers: {list(self.tiers)}")
        return self.tiers[name]

    def read_parts(self, tier_name):
        tier = self.tier(tier_name)
        for layer, shown in self._shown:
            layer.visible = shown
        for layer in self.psd.descendants():
            if "ignore" in tags_of(layer.name):
                layer.visible = False
        layer = tier.layer
        while layer is not None and layer is not self.psd:
            layer.visible = True
            layer = layer.parent
        parts = {}
        for layer, hidden in self._part_layers(tier.layer, False):
            part = self._render_part(layer, hidden)
            if part is None:
                continue
            if part.name in parts:
                raise ValueError(f"Tier '{tier_name}' has two layers named '{part.name}'")
            parts[part.name] = part
        if not parts:
            raise ValueError(f"Tier '{tier_name}' has no drawable layers")
        return parts

    def _part_layers(self, parent, parent_hidden):
        for layer in list(parent):
            tags = tags_of(layer.name)
            if "ignore" in tags or isinstance(layer, AdjustmentLayer) or layer.clipping:
                continue
            hidden = parent_hidden or not layer.visible
            if layer.is_group() and "merge" not in tags:
                layer.visible = True
                yield from self._part_layers(layer, hidden)
            else:
                yield layer, hidden

    def _render_part(self, layer, hidden):
        layer.visible = True
        left, top, right, bottom = layer.bbox
        if right <= left or bottom <= top:
            return None
        image = layer.composite(viewport=(left, top, right, bottom), force=True)
        if image is None:
            return None
        image = image.convert("RGBA")
        box = image.getbbox()
        if box is None:
            return None
        rect = (left + box[0], top + box[1], box[2] - box[0], box[3] - box[1])
        return Part(clean_name(layer.name), rect, image.crop(box), hidden, self._warnings(layer))

    def _warnings(self, layer):
        warnings = []
        inside = list(layer.descendants()) if layer.is_group() else []
        inside += list(getattr(layer, "clip_layers", []) or [])
        if any(isinstance(item, AdjustmentLayer) and item.visible for item in inside):
            warnings.append("uses a colour-adjustment layer: colours may differ from Photoshop")
        if any(item.visible and item.has_effects() for item in [layer, *inside]):
            warnings.append("uses layer effects: the look may differ from Photoshop")
        unknown = tags_of(layer.name) - HANDLED_TAGS
        if unknown:
            warnings.append(f"has tags this tool does not use: {sorted(unknown)}")
        return warnings


def flatten(parts, size, show_hidden=False):
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    for part in parts.values():
        if part.hidden and not show_hidden:
            continue
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        layer.paste(part.image, part.rect[:2])
        canvas = Image.alpha_composite(canvas, layer)
    return canvas
