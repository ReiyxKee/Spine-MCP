import copy
import os
import re
import time

from . import spine_cli, window
from .animate import duration
from .attachments import source_mesh

SETTING = "SPINE_LIVE_VIEW"
OPEN_SECONDS = 45
SAVE_SECONDS = 5


def show_after_change(project, skin=None):
    choice = os.environ.get(SETTING)
    if choice not in ("on", "off"):
        raise spine_cli.SpineError(f"{SETTING} must be on or off in the MCP server's environment")
    if choice == "off":
        return "live view is off"
    try:
        return show(project, skin or project.layout.get("shown_skin") or project.skin_names[0])
    except (spine_cli.SpineError, OSError) as error:
        return f"the change is saved, but the Spine window could not show it: {error}"


def show(project, skin):
    return f"showing {_open(project, one_skin_copy(project, skin), skin)} with skin '{skin}'"


def play(project, skin, animation):
    animations = project.skeleton["animations"]
    if animation not in animations:
        raise ValueError(f"Animation '{animation}' does not exist. Animations: {sorted(animations)}")
    skeleton = one_skin_copy(project, skin)
    skeleton["animations"] = {animation: skeleton["animations"][animation]}
    name = _open(project, skeleton, skin)
    window.wait_until_still()
    for action in ("Setup/Animate Mode", "Next Animation", "Zoom To Fit"):
        window.press(action)
        window.wait_until_still()
    seconds = duration(animations[animation])
    window.press("Play Forward")
    time.sleep(seconds + 0.5)
    if not window.is_moving(seconds + 0.5):
        window.press("Repeat")
        window.press("Play Forward")
        time.sleep(seconds + 0.5)
        if not window.is_moving(seconds + 0.5):
            raise spine_cli.SpineError(f"'{animation}' is open in Spine but does not move: use look_at_spine")
    return f"'{animation}' is playing in a loop in {name} with skin '{skin}'"


def _open(project, skeleton, skin):
    _clear_unsaved_changes()
    project.layout["shown_skin"] = skin
    project.save()
    path, older = project.write_live_copy(skeleton)
    spine_cli.open_window(path)
    window.wait_until_open(path.stem, OPEN_SECONDS)
    for old in older:
        old.unlink(missing_ok=True)
    return path.name


def _clear_unsaved_changes():
    unsaved = [title.partition(" - *")[2] for title in window.spine_titles() if " - *" in title]
    if not unsaved:
        return
    if not re.search(r"_live_\d+$", unsaved[0]):
        raise spine_cli.SpineError(
            f"a person has unsaved work in '{unsaved[0]}' in the Spine window. Ask them to save it first")
    window.press("Save Project")
    deadline = time.monotonic() + SAVE_SECONDS
    while any(" - *" in title for title in window.spine_titles()):
        if time.monotonic() > deadline:
            raise spine_cli.SpineError(f"Spine did not save the throwaway copy '{unsaved[0]}': use look_at_spine")
        time.sleep(window.POLL_SECONDS)


def one_skin_copy(project, skin):
    skeleton = copy.deepcopy(project.skeleton)
    attachments = copy.deepcopy(project.skin(skin)["attachments"])
    for slot, items in attachments.items():
        for name, attachment in items.items():
            if attachment.get("type") == "linkedmesh":
                items[name] = source_mesh(project, slot, attachment)
    skeleton["skins"] = [{"name": "default", "attachments": attachments}]
    return skeleton
