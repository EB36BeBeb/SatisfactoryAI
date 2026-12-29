"""Win32 window focus & hardware scan-code SendInput driver for Unreal Engine 5.6."""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001

SW_RESTORE = 9
WM_CLOSE = 0x0010

SCANCODES: dict[str, int] = {
    "esc": 0x01,
    "w": 0x11,
    "e": 0x12,
    "enter": 0x1C,
    "a": 0x1E,
    "s": 0x1F,
    "d": 0x20,
    "space": 0x39,
}

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class _INPUTUnion(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("union", _INPUTUnion),
    ]


if IS_WINDOWS and ctypes.sizeof(ctypes.c_void_p) == 8:
    assert ctypes.sizeof(INPUT) == 40, f"Unexpected Win64 INPUT size: {ctypes.sizeof(INPUT)}"


def _user32() -> ctypes.WinDLL:
    if not IS_WINDOWS:
        raise RuntimeError("Win32 input driver is only available on Windows")
    return ctypes.windll.user32


def find_satisfactory_hwnd() -> int | None:
    """Locate visible top-level UnrealWindow belonging to Satisfactory."""
    if not IS_WINDOWS:
        return None
    user32 = _user32()
    matches: list[int] = []

    enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        title_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
        if cls_buf.value == "UnrealWindow" and "Satisfactory" in title_buf.value:
            matches.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(enum_proc_t(callback), 0)
    return matches[0] if matches else None


def focus_window(hwnd: int) -> bool:
    """Restore and focus the target window."""
    if not IS_WINDOWS:
        return False
    user32 = _user32()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    ok = bool(user32.SetForegroundWindow(hwnd))
    time.sleep(0.15)
    return ok


def _send_inputs(items: list[INPUT]) -> int:
    user32 = _user32()
    arr = (INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))


def set_key_state(key: str, down: bool) -> None:
    """Press or release a keyboard key by hardware scan code."""
    sc = SCANCODES[key.lower()]
    flags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    inp = INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUTUnion(ki=KEYBDINPUT(wVk=0, wScan=sc, dwFlags=flags, time=0, dwExtraInfo=0)),
    )
    _send_inputs([inp])


def release_all_keys() -> None:
    """Release all movement/interaction keys to prevent stuck input."""
    if not IS_WINDOWS:
        return
    for key in ("w", "a", "s", "d", "e", "space"):
        set_key_state(key, down=False)


def tap_key(key: str, hold_sec: float = 0.06) -> None:
    """Tap a scan-code key for `hold_sec` seconds."""
    set_key_state(key, down=True)
    try:
        time.sleep(hold_sec)
    finally:
        set_key_state(key, down=False)


def send_unicode_text(text: str, char_delay_sec: float = 0.015) -> None:
    """Type Unicode characters into an active UMG text box (e.g., in-game chat)."""
    for ch in text:
        code = ord(ch)
        down_inp = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUTUnion(
                ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
            ),
        )
        up_inp = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUTUnion(
                ki=KEYBDINPUT(
                    wVk=0,
                    wScan=code,
                    dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        _send_inputs([down_inp, up_inp])
        if char_delay_sec > 0:
            time.sleep(char_delay_sec)


def send_chat_command(hwnd: int, command: str) -> None:
    """Open Satisfactory chat (`Enter`), type `command`, and submit (`Enter`)."""
    focus_window(hwnd)
    tap_key("enter")
    time.sleep(0.3)
    send_unicode_text(command)
    time.sleep(0.15)
    tap_key("enter")


def move_mouse_relative(dx: int, dy: int = 0) -> None:
    """Apply relative mouse movement delta for 3D camera yaw/pitch steering."""
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUTUnion(
            mi=MOUSEINPUT(
                dx=int(dx), dy=int(dy), mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0
            )
        ),
    )
    _send_inputs([inp])


def request_window_close(hwnd: int) -> None:
    """Send WM_CLOSE to request graceful game shutdown."""
    if not IS_WINDOWS:
        return
    _user32().PostMessageW(hwnd, WM_CLOSE, 0, 0)
