"""Host resource probes; no process is stopped or resource limit changed."""

import ctypes
import os
import sqlite3
import time

BACKOFF_SECONDS = (60, 120, 300, 600)


def retry_resource_read(operation, *, sleep=time.sleep, on_wait=None):
    """Retry startup/final ledger reads before/after the watched state-machine loop.

    KeyboardInterrupt and non-resource defects propagate. The caller keeps any
    heartbeat it already owns alive; this never acquires a second runner lock.
    """
    failures = 0
    while True:
        try:
            return operation()
        except (MemoryError, sqlite3.OperationalError) as error:
            if not transient_resource_error(error):
                raise
            delay = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)]
            failures += 1
            if on_wait:
                on_wait(error, delay)
            sleep(delay)


def transient_resource_error(error):
    if isinstance(error, MemoryError):
        return True
    if not isinstance(error, sqlite3.OperationalError):
        return False
    code = getattr(error, "sqlite_errorcode", None)
    return (
        code is not None
        and (code & 255)
        in (sqlite3.SQLITE_NOMEM, sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    ) or any(
        word in str(error).casefold()
        for word in (
            "out of memory",
            "nomem",
            "database is locked",
            "database table is locked",
        )
    )


def available_commit_bytes():
    if os.name != "nt":
        return None

    class Status(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            *[
                (name, ctypes.c_ulonglong)
                for name in (
                    "ullTotalPhys",
                    "ullAvailPhys",
                    "ullTotalPageFile",
                    "ullAvailPageFile",
                    "ullTotalVirtual",
                    "ullAvailVirtual",
                    "ullAvailExtendedVirtual",
                )
            ],
        ]

    value = Status()
    value.dwLength = ctypes.sizeof(value)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
        raise OSError("GlobalMemoryStatusEx could not read available commit capacity")
    return int(value.ullAvailPageFile)
