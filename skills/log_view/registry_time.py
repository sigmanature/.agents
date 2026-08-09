"""Filesystem time helpers for Log Registry's user-facing time contract.

Linux exposes birth time through statx even when Python's ``os.stat_result``
does not expose ``st_birthtime``.  The small fallback is intentionally
explicit: filesystems without a birth time use ctime as the closest stable
metadata time available to this runtime.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

_STATX_BTIME = 0x00000800
_AT_FDCWD = -100
_AT_STATX_SYNC_AS_STAT = 0


class _StatxTimestamp(ctypes.Structure):
    _fields_ = [
        ("tv_sec", ctypes.c_int64),
        ("tv_nsec", ctypes.c_uint32),
        ("__reserved", ctypes.c_int32),
    ]


class _Statx(ctypes.Structure):
    _fields_ = [
        ("stx_mask", ctypes.c_uint32),
        ("stx_blksize", ctypes.c_uint32),
        ("stx_attributes", ctypes.c_uint64),
        ("stx_nlink", ctypes.c_uint32),
        ("stx_uid", ctypes.c_uint32),
        ("stx_gid", ctypes.c_uint32),
        ("stx_mode", ctypes.c_uint16),
        ("__spare0", ctypes.c_uint16),
        ("stx_ino", ctypes.c_uint64),
        ("stx_size", ctypes.c_uint64),
        ("stx_blocks", ctypes.c_uint64),
        ("stx_attributes_mask", ctypes.c_uint64),
        ("stx_atime", _StatxTimestamp),
        ("stx_btime", _StatxTimestamp),
        ("stx_ctime", _StatxTimestamp),
        ("stx_mtime", _StatxTimestamp),
        ("stx_rdev_major", ctypes.c_uint32),
        ("stx_rdev_minor", ctypes.c_uint32),
        ("stx_dev_major", ctypes.c_uint32),
        ("stx_dev_minor", ctypes.c_uint32),
        ("stx_mnt_id", ctypes.c_uint64),
        ("stx_dio_mem_align", ctypes.c_uint32),
        ("stx_dio_offset_align", ctypes.c_uint32),
        ("__spare3", ctypes.c_uint64 * 12),
    ]


def _statx_birth_ns(path: Path) -> Optional[int]:
    if os.name != "posix":
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        statx = libc.statx
    except (AttributeError, OSError):
        return None
    statx.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(_Statx)]
    statx.restype = ctypes.c_int
    output = _Statx()
    if statx(_AT_FDCWD, os.fsencode(path), _AT_STATX_SYNC_AS_STAT, _STATX_BTIME, ctypes.byref(output)) != 0:
        return None
    if not output.stx_mask & _STATX_BTIME:
        return None
    return int(output.stx_btime.tv_sec) * 1_000_000_000 + int(output.stx_btime.tv_nsec)


@lru_cache(maxsize=32_768)
def birth_time_ns(path: str, inode: int, ctime_ns: int) -> int:
    """Return a source birth time, keyed by inode to avoid stale path reuse."""
    value = _statx_birth_ns(Path(path))
    return value if value is not None else int(ctime_ns)


def stat_birth_time_ns(path: Path, stat_result: os.stat_result) -> int:
    return birth_time_ns(str(path), int(stat_result.st_ino), int(stat_result.st_ctime_ns))


def iso_from_ns(value_ns: int) -> str:
    """Format a local ISO timestamp without discarding the source nanoseconds."""
    seconds, nanoseconds = divmod(int(value_ns), 1_000_000_000)
    base = _dt.datetime.fromtimestamp(seconds).strftime("%Y-%m-%dT%H:%M:%S")
    return f"{base}.{nanoseconds:09d}"
