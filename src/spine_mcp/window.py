import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image

from .spine_cli import SpineError, window_program

POLL_SECONDS = 0.25
PRINT_CLIENT_AREA = 1 | 2
SHOW_WITHOUT_FOCUS = 4
KEY_DOWN, KEY_UP = 0x0100, 0x0101
KEY_UP_FLAGS = 0xC0000000
KEY_SECONDS = 0.06
SETTLE_SECONDS = 15
MOVED_PIXELS = 150
HOTKEYS_FILE = Path.home() / "Spine" / "hotkeys.txt"
KEY_CODES = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "TAB": 0x09, "SPACE": 0x20}
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")
ENUM_CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
for library, name, result, arguments in (
    (user32, "GetDC", wintypes.HDC, [wintypes.HWND]),
    (user32, "ReleaseDC", ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
    (user32, "FindWindowExW", wintypes.HWND, [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]),
    (user32, "PostMessageW", wintypes.BOOL, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
    (user32, "ShowWindow", wintypes.BOOL, [wintypes.HWND, ctypes.c_int]),
    (user32, "PrintWindow", wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
    (gdi32, "CreateCompatibleDC", wintypes.HDC, [wintypes.HDC]),
    (gdi32, "CreateCompatibleBitmap", wintypes.HBITMAP, [wintypes.HDC, ctypes.c_int, ctypes.c_int]),
    (gdi32, "SelectObject", wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
    (gdi32, "DeleteObject", wintypes.BOOL, [wintypes.HGDIOBJ]),
    (gdi32, "DeleteDC", wintypes.BOOL, [wintypes.HDC]),
    (gdi32, "GetDIBits", ctypes.c_int, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]),
    (kernel32, "OpenProcess", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]),
    (kernel32, "CloseHandle", wintypes.BOOL, [wintypes.HANDLE]),
    (kernel32, "QueryFullProcessImageNameW", wintypes.BOOL,
     [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]),
):
    getattr(library, name).restype = result
    getattr(library, name).argtypes = arguments
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def spine_titles():
    return [title for _, title in _spine_windows()]


def wait_until_open(project_name, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(title.endswith(f" - {project_name}") for title in spine_titles()):
            return
        time.sleep(POLL_SECONDS)
    raise SpineError(
        f"the Spine window does not show '{project_name}' after {seconds} seconds. Titles: {spine_titles()}. "
        "It may be waiting for an answer, such as unsaved changes: use look_at_spine")


def keys_for(action, hotkeys):
    for line in hotkeys.splitlines():
        name, _, keys = line.rpartition(": ")
        if name.strip() == action and keys.strip():
            names = [key.strip().strip("'") for key in keys.split("+")]
            unknown = [key for key in names if key not in KEY_CODES and not (len(key) == 1 and key.isalnum())]
            if unknown:
                raise SpineError(f"the Spine shortcut for '{action}' uses keys this tool cannot press: {unknown}")
            return [KEY_CODES.get(key) or ord(key.upper()) for key in names]
    raise SpineError(f"'{action}' has no shortcut in {HOTKEYS_FILE}")


def press(action):
    codes = keys_for(action, HOTKEYS_FILE.read_text(encoding="utf-8"))
    handle, _ = _spine_window()
    canvas = user32.FindWindowExW(handle, None, "SunAwtCanvas", None)
    target = canvas and user32.FindWindowExW(canvas, None, "LWJGL", None)
    if not target:
        raise SpineError("the Spine window has no drawing area to send shortcuts to")
    for message, order, flags in ((KEY_DOWN, codes, 0), (KEY_UP, codes[::-1], KEY_UP_FLAGS)):
        for code in order:
            user32.PostMessageW(target, message, code, 1 | user32.MapVirtualKeyW(code, 0) << 16 | flags)
            time.sleep(KEY_SECONDS)


def wait_until_still():
    deadline = time.monotonic() + SETTLE_SECONDS
    while time.monotonic() < deadline:
        if not is_moving(POLL_SECONDS * 2):
            return
    raise SpineError(f"the Spine window did not finish loading in {SETTLE_SECONDS} seconds: use look_at_spine")


def is_moving(seconds):
    first = np.asarray(capture()[1], np.int16)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS / 2)
        now = np.asarray(capture()[1], np.int16)
        if now.shape == first.shape and (np.abs(now - first).max(axis=2) > 16).sum() > MOVED_PIXELS:
            return True
    return False


def capture():
    handle, title = _spine_window()
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, SHOW_WITHOUT_FOCUS)
        time.sleep(1)
    area = wintypes.RECT()
    user32.GetClientRect(handle, ctypes.byref(area))
    width, height = area.right, area.bottom
    screen = user32.GetDC(handle)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    previous = gdi32.SelectObject(memory, bitmap)
    try:
        user32.PrintWindow(handle, memory, PRINT_CLIENT_AREA)
        gdi32.SelectObject(memory, previous)
        header = np.array([40, width, -height, 1 | 32 << 16, 0, 0, 0, 0, 0, 0], np.int32)
        pixels = np.empty((height, width, 4), np.uint8)
        gdi32.GetDIBits(memory, bitmap, 0, height, pixels.ctypes.data, header.ctypes.data, 0)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(handle, screen)
    return title, Image.fromarray(pixels[..., [2, 1, 0]].copy())


def _spine_window():
    windows = _spine_windows()
    if not windows:
        raise SpineError("no Spine window is open")
    return windows[0]


def _spine_windows():
    program = os.path.normcase(window_program())
    found = []

    def check(handle, _):
        if user32.IsWindowVisible(handle) and _program(handle) == program:
            buffer = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(wintypes.HWND(handle), buffer, 512)
            found.append((handle, buffer.value))
        return True

    user32.EnumWindows(ENUM_CALLBACK(check), 0)
    return found


def _program(handle):
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(process_id))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id.value)
    if not process:
        return None
    buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size))
    kernel32.CloseHandle(process)
    return os.path.normcase(Path(buffer.value))
