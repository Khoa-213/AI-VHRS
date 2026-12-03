"""Is a process still the one that wrote a file? (S4, 2026-12-03)

A process id alone is not enough: Windows reuses them. A process is named here by its id AND the moment it was created; the
pair never repeats. `start_mark(pid)` returns that moment as an integer, or None when no such process runs (or it cannot be
read: callers then treat the owner as possibly alive).
"""
from __future__ import annotations

import os
import sys

ALIVE, GONE, UNKNOWN = "alive", "gone", "unknown"


def start_mark(pid: int) -> int | None:
    if pid <= 0:
        return None
    if sys.platform == "win32":
        return _start_mark_windows(pid)
    try:                                                         # Linux: field 22 of /proc/<pid>/stat, clock ticks since boot
        with open(f"/proc/{pid}/stat", encoding="ascii") as f:
            return int(f.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except OSError:
            pass
        return 0                                                 # alive, moment unknown


def _start_mark_windows(pid: int) -> int | None:
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, int(pid))                    # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        # 87 = no such process. Access denied (5) means a process of another user is there: alive, moment unknown.
        return None if ctypes.get_last_error() == 87 else 0
    try:
        code = wintypes.DWORD()
        if k.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:     # 259 = STILL_ACTIVE
            return None                                          # exited; the handle only outlives it
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *[ctypes.byref(t) for t in times]):
            return 0
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        k.CloseHandle(h)


def owner_state(pid: int, mark: int | None) -> str:
    """GONE only when it is certain: no process with that id, or one created at another moment (the id was reused)."""
    now = start_mark(pid)
    if now is None:
        return GONE
    if mark is not None and now != 0 and now != mark:
        return GONE
    return ALIVE if mark is not None and now == mark else UNKNOWN
