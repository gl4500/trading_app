"""Single-instance lock: a Windows named kernel mutex in the Global namespace (addendum C1).

The kernel releases the mutex when its owner dies (WAIT_ABANDONED), so there is
no file-based stale reclaim and no reclaim race. A live owner keeps the lock
regardless of age. Any unexpected API result fails closed; there is no
fallback to a Local mutex or to a lock file. Scheduled and manual runs must use
the same Windows account (README).
"""
from __future__ import annotations

import ctypes
from typing import Any, Optional

MUTEX_NAME = "Global\\trading_app_offsite_backup"
WAIT_OBJECT_0 = 0x0
WAIT_ABANDONED = 0x80
WAIT_TIMEOUT = 0x102

ACQUIRED = "acquired"
ABANDONED = "abandoned"  # acquired after a dead owner
BUSY = "busy"  # a live owner holds it


class LockUnavailable(Exception):
    """The lock state could not be determined (access denied, API error): refuse to run."""


def _kernel32() -> Any:
    if not hasattr(ctypes, "WinDLL"):
        raise LockUnavailable("Windows kernel mutex API not available on this platform")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.WaitForSingleObject.restype = ctypes.c_uint32
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.ReleaseMutex.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


class NamedMutexLock:
    def __init__(self, name: str = MUTEX_NAME, kernel32: Optional[Any] = None,
                 get_last_error: Optional[Any] = None) -> None:
        # Windows-only APIs are resolved lazily (X-29) so the module imports anywhere; real use
        # off Windows raises LockUnavailable at acquire() - fail closed, never a substitute lock.
        self.name = name
        self._k = kernel32
        self._last_error = get_last_error or getattr(ctypes, "get_last_error", lambda: -1)
        self._handle: Optional[int] = None
        self._owned = False

    def acquire(self) -> str:
        if self._k is None:
            self._k = _kernel32()
        handle = self._k.CreateMutexW(None, 0, self.name)
        if not handle:
            raise LockUnavailable(f"CreateMutexW failed (error {self._last_error()})")
        self._handle = handle
        result = self._k.WaitForSingleObject(handle, 0)
        if result == WAIT_OBJECT_0:
            self._owned = True
            return ACQUIRED
        if result == WAIT_ABANDONED:
            self._owned = True
            return ABANDONED
        self._k.CloseHandle(handle)
        self._handle = None
        if result == WAIT_TIMEOUT:
            return BUSY
        raise LockUnavailable(f"WaitForSingleObject returned {result:#x} (error {self._last_error()})")

    @property
    def owned(self) -> bool:
        return self._owned

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            if self._owned:
                self._k.ReleaseMutex(self._handle)
        finally:
            self._k.CloseHandle(self._handle)
            self._handle = None
            self._owned = False

    def __enter__(self) -> "NamedMutexLock":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
