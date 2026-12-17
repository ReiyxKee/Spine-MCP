import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

TIMEOUT_SECONDS = 300
_lock = threading.Lock()


class SpineError(RuntimeError):
    pass


def spine_version():
    return _setting("SPINE_VERSION")


def _setting(name):
    value = os.environ.get(name)
    if not value:
        raise SpineError(f"{name} is not set in the MCP server's environment")
    return value


def run_spine(*args):
    command = [_setting("SPINE_EXE"), "-u", spine_version(), *map(str, args)]
    with _lock, tempfile.TemporaryDirectory() as empty_dir:
        result = subprocess.run(
            command, cwd=empty_dir, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS,
        )
    lines = [line.strip() for line in (result.stdout + "\n" + result.stderr).splitlines()]
    errors = [
        " ".join(lines[i:i + 3]) for i, line in enumerate(lines) if line.startswith("ERROR")
    ]
    if errors or result.returncode != 0:
        raise SpineError("; ".join(errors) or f"Spine stopped with exit code {result.returncode}")
    return [line for line in lines if line.startswith("WARNING")]


def window_program():
    return Path(_setting("SPINE_EXE")).with_suffix(".exe")


def open_window(path):
    subprocess.Popen(
        [str(window_program()), "-u", spine_version(), "--reuse-instance", str(path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )


def import_skeleton(json_path, spine_path, name):
    return run_spine("-i", json_path, "-o", spine_path, "-r", name)


def export_with_settings(spine_path, output_dir, settings):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as settings_dir:
        settings_path = Path(settings_dir) / "settings.export.json"
        settings_path.write_text(json.dumps(settings), encoding="utf-8")
        return run_spine("-i", spine_path, "-o", output_dir, "-e", settings_path)


def export_default_json(spine_path, output_dir):
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    return run_spine("-i", spine_path, "-o", output_dir, "-e", "json")
