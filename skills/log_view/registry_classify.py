"""Focused file classification for the Log Registry.

Only four user-visible file types exist by design:
- log: runtime/text logs
- result: TSV/CSV experimental results
- document: Markdown summaries, checkpoints, and notes
- config: JSON manifests and metadata
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from registry_store import FILE_TYPES, guess_type
from registry_time import iso_from_ns, stat_birth_time_ns

CATEGORIES = [
    "logcat", "kernel_log", "cvd_boot", "qemu_launch", "worklog",
    "script_log", "build_log", "event_layer", "xfstests", "fio_bench",
    "experiment", "fail_receipt", "provenance", "system", "other",
]

CAT_LABELS = {
    "logcat": "Logcat", "kernel_log": "Kernel Log", "cvd_boot": "CVD Boot",
    "qemu_launch": "QEMU Launch", "worklog": "Worklog", "script_log": "Script Log",
    "build_log": "Build Log", "event_layer": "Event Layer", "xfstests": "xfstests",
    "fio_bench": "FIO Bench", "experiment": "Experiment", "fail_receipt": "Fail Receipt",
    "provenance": "Provenance", "system": "System",
    "other": "Other",
}

_CATEGORY_RULES = [
    ("logcat", "logcat"), ("guest_console", "cvd_boot"), ("dumpsys", "cvd_boot"),
    ("qemu", "qemu_launch"), ("dmesg", "kernel_log"), ("sysrq", "kernel_log"),
    ("ftrace_mm", "kernel_log"), ("kernel", "kernel_log"), ("make.log", "build_log"),
    ("makelog", "build_log"), ("orchestrator", "xfstests"), ("recheck", "xfstests"),
    ("xfstests", "xfstests"), ("fio", "fio_bench"), ("run_manifest", "experiment"),
    ("manifest", "experiment"), ("checkpoint", "experiment"), ("fail_summary", "fail_receipt"),
    ("provenance", "provenance"), ("summary", "experiment"),
    ("results", "experiment"), ("derived", "experiment"), ("vmstat", "experiment"),
    ("raw_samples", "experiment"), ("buddyinfo", "experiment"), ("cycle_timing", "experiment"),
    ("synthetic_", "experiment"), ("fatal_scan", "experiment"),
]

SCAN_SUFFIXES = (".log", ".txt", ".csv", ".tsv", ".json", ".md", ".markdown")
SCAN_SKIP_PATTERNS = (
    "logcat_all_threadtime.txt", "bugreport", "log_registry.json", "log_registry.state.json", "log_registry.service.log",
    ".swap", ".img", ".bin", ".jar", ".apk", ".zip", ".tar", ".gz", ".xz",
    ".so", ".dex", ".oat", ".vdex", ".art", ".pyc", ".o", ".ko", ".dtb",
)
SCAN_MIN_BYTES = 1
# Files above this size are never experiment logs/results (images, dumps,
# swap files); skipping them avoids stat/classify cost during scans.
SCAN_MAX_BYTES = 512 * 1024 * 1024


def is_supported_file(path: str | Path) -> bool:
    return guess_type(str(path)) in FILE_TYPES


def should_skip(path: Path, size_bytes: int) -> bool:
    lower = path.name.lower()
    return (
        size_bytes < SCAN_MIN_BYTES
        or size_bytes > SCAN_MAX_BYTES
        or any(pattern in lower for pattern in SCAN_SKIP_PATTERNS)
    )


def guess_category(path: str | Path) -> str:
    text = str(path).replace("\\", "/").lower()
    name = Path(path).name.lower()
    if "/.worklog/" in text or text.startswith(".worklog/"):
        for needle, category in _CATEGORY_RULES:
            if needle in name:
                return category
        return "experiment" if ("/trials/" in text or "/rounds/" in text) else "worklog"
    if "/event_layer/" in text or text.startswith("event_layer/"):
        for needle, category in _CATEGORY_RULES:
            if needle in name:
                return category
        return "event_layer"
    for needle, category in _CATEGORY_RULES:
        if needle in name:
            return category
    return "experiment" if Path(path).suffix.lower() in (".csv", ".tsv", ".json") else "other"


def extract_experiment_path(relpath: str) -> str:
    """Return the existing experiment-tree payload format, or an empty string."""
    normalized = relpath.replace("\\", "/")
    if normalized.startswith(".worklog/"):
        root_name, after = "workspace", normalized[len(".worklog/"):]
    else:
        marker = "/.worklog/"
        index = normalized.find(marker)
        if index < 0:
            return ""
        root = normalized[:index].rstrip("/")
        root_name = root.rsplit("/", 1)[-1] if root else "workspace"
        after = normalized[index + len(marker):]
    parts = [part for part in after.split("/") if part]
    if len(parts) < 2:
        return ""
    segment = "rounds" if "rounds" in parts else ("trials" if "trials" in parts else "")
    if segment:
        seg_index = parts.index(segment)
        if seg_index + 1 >= len(parts):
            return ""
        exp, trial, file_start = "/".join(parts[:seg_index]), parts[seg_index + 1], seg_index + 2
    else:
        exp, trial, file_start = parts[0], "", 1
    cell = ""
    if file_start + 1 < len(parts) and parts[file_start] == "cells":
        cell, file_start = parts[file_start + 1], file_start + 2
    file_name = "/".join(parts[file_start:]) if file_start < len(parts) else ""
    label = exp.rsplit("/", 1)[-1] if exp else root_name
    return json.dumps(
        {"root": root_name, "exp": exp, "exp_label": label, "trial": trial, "round": trial, "cell": cell, "file": file_name},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def experiment_owner_directory(path: Path) -> Optional[Path]:
    """Return the owning trial, otherwise experiment, directory for a worklog file."""
    parts = path.parts
    try:
        worklog_index = max(index for index, part in enumerate(parts) if part == ".worklog")
    except ValueError:
        return None
    after = parts[worklog_index + 1:]
    if not after:
        return None
    if "trials" in after or "rounds" in after:
        seg = "rounds" if "rounds" in after else "trials"
        seg_index = after.index(seg)
        if seg_index + 1 < len(after):
            return Path(*parts[:worklog_index + seg_index + 3])
    return Path(*parts[:worklog_index + 2])


def classify(path: Path, workspace: Path, *, category: Optional[str] = None, file_type: Optional[str] = None, pre_stat: Optional[os.stat_result] = None, pre_relative: Optional[str] = None) -> Optional[dict]:
    """Return stable user metadata, plus a watcher-private source signature.

    ``pre_stat``/``pre_relative`` let callers that already stat'ed or
    relativized the file (the watcher) avoid repeating the same syscalls;
    this matters when a scan pass touches hundreds of thousands of files.
    """
    if pre_stat is None:
        if not path.is_file():
            return None
        try:
            source_stat = path.stat()
        except OSError:
            return None
    else:
        source_stat = pre_stat
    if should_skip(path, source_stat.st_size):
        return None
    if pre_relative is not None:
        relative = pre_relative
    else:
        try:
            relative = str(path.resolve().relative_to(workspace.resolve())).replace("\\", "/")
        except ValueError:
            relative = str(path.resolve())
    detected_type = file_type or guess_type(relative)
    if detected_type not in FILE_TYPES:
        return None
    owner = experiment_owner_directory(path)
    created_source = owner or path
    try:
        created_stat = created_source.stat()
    except OSError:
        created_source, created_stat = path, source_stat
    # created_at orders an experiment/trial as one stable group; updated_at
    # orders files within it. mtime_ns + size below are watcher-only metadata.
    return {
        "path": relative,
        "category": category or guess_category(relative),
        "file_type": detected_type,
        "experiment_path": extract_experiment_path(relative),
        "created_at": iso_from_ns(stat_birth_time_ns(created_source, created_stat)),
        "updated_at": iso_from_ns(int(source_stat.st_mtime_ns)),
        "source_mtime_ns": int(source_stat.st_mtime_ns),
        "size_bytes": int(source_stat.st_size),
        "is_dir": False,
    }
