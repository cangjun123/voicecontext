from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_USER32: ctypes.WinDLL | None = None
_KERNEL32: ctypes.WinDLL | None = None


@dataclass(slots=True)
class ForegroundInfo:
    process: str = ""
    title: str = ""
    pid: int = 0
    hwnd: int = 0


def _win32_dlls() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    global _USER32, _KERNEL32
    if _USER32 is None or _KERNEL32 is None:
        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        _USER32 = user32
        _KERNEL32 = kernel32
    return _USER32, _KERNEL32


def _info_from_hwnd(hwnd: int) -> ForegroundInfo:
    if os.name != "nt" or not hwnd:
        return ForegroundInfo()
    user32, kernel32 = _win32_dlls()
    handle_val = int(hwnd)
    length = max(0, int(user32.GetWindowTextLengthW(handle_val)))
    title_buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(handle_val, title_buffer, length + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle_val, ctypes.byref(pid))
    process_name = ""
    if pid.value:
        proc_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if proc_handle:
            try:
                size = wintypes.DWORD(32768)
                path_buffer = ctypes.create_unicode_buffer(size.value)
                if kernel32.QueryFullProcessImageNameW(proc_handle, 0, path_buffer, ctypes.byref(size)):
                    process_name = Path(path_buffer.value).name
            finally:
                kernel32.CloseHandle(proc_handle)
    return ForegroundInfo(
        process=process_name,
        title=title_buffer.value,
        pid=int(pid.value),
        hwnd=handle_val,
    )


def get_foreground_info() -> ForegroundInfo:
    if os.name != "nt":
        return ForegroundInfo()
    user32, _ = _win32_dlls()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ForegroundInfo()
    return _info_from_hwnd(int(hwnd))


def get_window_info_at_point(x: int, y: int, ignore_pid: int = 0) -> ForegroundInfo:
    if os.name != "nt":
        return ForegroundInfo()
    user32, _ = _win32_dlls()
    raw_hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    hwnd = 0
    if raw_hwnd:
        root_hwnd = user32.GetAncestor(raw_hwnd, GA_ROOT)
        hwnd = int(root_hwnd or raw_hwnd)
    info = _info_from_hwnd(hwnd) if hwnd else ForegroundInfo()
    if not info.hwnd or (ignore_pid and info.pid == ignore_pid):
        fallback = get_foreground_info()
        if ignore_pid and fallback.pid == ignore_pid:
            return ForegroundInfo()
        return fallback
    return info


def activate_window(hwnd: int) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32, _ = _win32_dlls()
        return bool(user32.SetForegroundWindow(int(hwnd)))
    except (AttributeError, OSError, ctypes.ArgumentError):
        return False
