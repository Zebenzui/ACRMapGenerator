"""The game as Windows sees it: whether it runs, whether it still has a window, and whether it holds a file
open. Nothing here reads or changes the game's memory. Away from Windows: never running."""

from __future__ import annotations

import ctypes
import os
import time
from pathlib import Path

GAME_EXES = ("acr.exe", "acr-win64-shipping.exe")
WINDOWLESS_S = 12.0  # without a window for this long: the game was closed and its process did not end
STARTING_S = 60.0  # a game just started has no window yet

_windowless: dict[int, float] = {}  # pid -> when it was first seen without a window (time.monotonic)

if os.name == "nt":
    from ctypes import wintypes as w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    _INVALID = ctypes.c_void_p(-1).value

    class _Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", w.DWORD),
            ("cntUsage", w.DWORD),
            ("th32ProcessID", w.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", w.DWORD),
            ("cntThreads", w.DWORD),
            ("th32ParentProcessID", w.DWORD),
            ("pcPriClassBase", w.LONG),
            ("dwFlags", w.DWORD),
            ("szExeFile", w.WCHAR * 260),
        ]

    _WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    _k32.CreateToolhelp32Snapshot.restype = w.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    _k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(_Entry)]
    _k32.OpenProcess.restype = w.HANDLE
    _k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    _k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    _k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    _k32.GetProcessTimes.argtypes = [w.HANDLE, *[ctypes.POINTER(w.FILETIME)] * 4]
    _k32.CloseHandle.argtypes = [w.HANDLE]
    _k32.CreateFileW.restype = w.HANDLE
    _k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    _u32.EnumWindows.argtypes = [_WNDENUMPROC, w.LPARAM]
    _u32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    _u32.IsWindowVisible.argtypes = [w.HWND]
    _nt.NtQueryInformationFile.argtypes = [w.HANDLE, w.LPVOID, w.LPVOID, w.ULONG, ctypes.c_int]


def pids() -> list[int]:
    """The game's processes."""
    if os.name != "nt":
        return []
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snap == _INVALID:
        return []
    found, e = [], _Entry(dwSize=ctypes.sizeof(_Entry))
    try:
        more = _k32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            if e.szExeFile.lower() in GAME_EXES:
                found.append(e.th32ProcessID)
            more = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return found


def _with_window() -> set[int]:
    """The processes that have a visible window."""
    seen: set[int] = set()

    @_WNDENUMPROC
    def one(hwnd, _):
        if _u32.IsWindowVisible(hwnd):
            pid = w.DWORD()
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            seen.add(pid.value)
        return True

    _u32.EnumWindows(one, 0)
    return seen


def _age(pid: int) -> float:
    """Seconds since the process started (0 when it cannot be asked)."""
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0.0
    try:
        t = [w.FILETIME() for _ in range(4)]
        if not _k32.GetProcessTimes(h, *map(ctypes.byref, t)):
            return 0.0
        started = ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime) / 1e7 - 11644473600  # since 1601, in 100 ns
        return max(0.0, time.time() - started)
    finally:
        _k32.CloseHandle(h)


def _stuck(running: list[int]) -> list[int]:
    """Of the game's processes, those whose window went and that did not end: seen without one for WINDOWLESS_S."""
    shown, now = _with_window(), time.monotonic()
    for pid in list(_windowless):
        if pid not in running or pid in shown:
            _windowless.pop(pid, None)
    for pid in running:
        if pid not in shown:
            _windowless.setdefault(pid, now)
    return [p for p in running if p in _windowless and now - _windowless[p] >= WINDOWLESS_S and _age(p) >= STARTING_S]


def state() -> str:
    """ "closed", "open", or "stuck": closed by the player, but its process still there with no window. Steam opens no
    other game until it ends. Asked again and again by the page: one look alone does not tell a game that is closing."""
    running = pids()
    if not running:
        _windowless.clear()
        return "closed"
    return "stuck" if len(_stuck(running)) == len(running) else "open"


def end_stuck(timeout_s: float = 10.0) -> int:
    """End the game's processes that are stuck (state), and only those: how many. A game with a window is never ended."""
    ended = 0
    for pid in _stuck(pids()):
        h = _k32.OpenProcess(0x1 | 0x100000, False, pid)  # PROCESS_TERMINATE, SYNCHRONIZE
        if not h:
            raise RuntimeError("Windows does not let the app end the game: end acr.exe in the Task Manager")
        try:
            if not _k32.TerminateProcess(h, 1) or _k32.WaitForSingleObject(h, int(timeout_s * 1000)) != 0:
                raise RuntimeError("the game's process did not end: end acr.exe in the Task Manager")
            ended += 1
        finally:
            _k32.CloseHandle(h)
    return ended


def held_by_game(path: Path) -> bool:
    """Whether the game has this file open. Only the file's attributes are asked for, shared with everyone, so it never
    gets in the way of the game opening it."""
    if os.name != "nt":
        return False
    h = _k32.CreateFileW(str(path), 0x80, 0x7, None, 3, 0, None)  # FILE_READ_ATTRIBUTES, share all, OPEN_EXISTING
    if h == _INVALID or h is None:
        return False
    try:
        buf, io = (ctypes.c_size_t * 130)(), (ctypes.c_size_t * 2)()
        # FileProcessIdsUsingFileInformation: a count, then the process ids
        if _nt.NtQueryInformationFile(h, io, buf, ctypes.sizeof(buf), 47) != 0:
            return False
        users = {buf[1 + i] for i in range(min(buf[0] & 0xFFFFFFFF, 129))}
    finally:
        _k32.CloseHandle(h)
    return bool(users & set(pids()))
