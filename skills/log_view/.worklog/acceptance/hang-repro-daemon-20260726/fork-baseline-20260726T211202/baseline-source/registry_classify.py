"""Focused file classification for the Log Registry UI.

Only four user-visible file types exist by design:
- log: runtime/text logs
- result: TSV/CSV experimental results
- document: Markdown summaries, checkpoints, and notes
- config: JSON manifests and metadata

Categories remain compatible with the original dashboard but are not a second
classification hierarchy; they are merely optional filter chips/search terms.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from registry_store import FILE_TYPES, guess_type

CATEGORIES = [
    "logcat", "kernel_log", "cvd_boot", "qemu_launch", "worklog",
    "script_log", "build_log", "event_layer", "xfstests", "fio_bench",
    "experiment", "system", "other",
]

CAT_LABELS = {
    "logcat": "Logcat", "kernel_log": "Kernel Log", "cvd_boot": "CVD Boot",
    "qemu_launch": "QEMU Launch", "worklog": "Worklog", "script_log": "Script Log",
    "build_log": "Build Log", "event_layer": "Event Layer", "xfstests": "xfstests",
    "fio_bench": "FIO Bench", "experiment": "Experiment", "system": "System",
    "other": "Other",
}

# First match wins.  Rules intentionally retain the original familiar category
# names without exposing a new role/domain taxonomy.
_CATEGORY_RULES = [
    ("logcat", "logcat"),
    ("guest_console", "cvd_boot"),
    ("dumpsys", "cvd_boot"),
    ("qemu", "qemu_launch"),
    ("dmesg", "kernel_log"),
    ("sysrq", "kernel_log"),
    ("ftrace_mm", "kernel_log"),
    ("kernel", "kernel_log"),
    ("make.log", "build_log"),
    ("makelog", "build_log"),
    ("orchestrator", "xfstests"),
    ("recheck", "xfstests"),
    ("xfstests", "xfstests"),
    ("fio", "fio_bench"),
    ("run_manifest", "experiment"),
    ("manifest", "experiment"),
    ("checkpoint", "experiment"),
    ("summary", "experiment"),
    ("results", "experiment"),
    ("derived", "experiment"),
    ("vmstat", "experiment"),
    ("raw_samples", "experiment"),
    ("buddyinfo", "experiment"),
    ("cycle_timing", "experiment"),
    ("synthetic_", "experiment"),
    ("fatal_scan", "experiment"),
]

SCAN_SUFFIXES = (".log", ".txt", ".csv", ".tsv", ".json", ".md", ".markdown")
SCAN_SKIP_PATTERNS = (
    "logcat_all_threadtime.txt",
    "bugreport",
    "log_registry.json",
    "log_registry.state.json",
    "log_registry.service.log",
)
SCAN_MIN_BYTES = 1


def is_supported_file(path: str | Path) -> bool:
    return guess_type(str(path)) in FILE_TYPES


def should_skip(path: Path, size_bytes: int) -> bool:
    lower = path.name.lower()
    return size_bytes < SCAN_MIN_BYTES or any(pattern in lower for pattern in SCAN_SKIP_PATTERNS)


def guess_category(path: str | Path) -> str:
    text = str(path).replace("\\", "/").lower()
    name = Path(path).name.lower()
    if "/.worklog/" in text or text.startswith(".worklog/"):
        # A generic worklog note remains a worklog; concrete trial output is
        # surfaced as Experiment so the existing pills help find run files.
        for needle, category in _CATEGORY_RULES:
            if needle in name:
                return category
        if "/trials/" in text:
            return "experiment"
        return "worklog"
    if "/event_layer/" in text or text.startswith("event_layer/"):
        for needle, category in _CATEGORY_RULES:
            if needle in name:
                return category
        return "event_layer"
    for needle, category in _CATEGORY_RULES:
        if needle in name:
            return category
    suffix = Path(path).suffix.lower()
    if suffix in (".csv", ".tsv", ".json"):
        return "experiment"
    return "other"


def extract_experiment_path(relpath: str) -> str:
    """Return the existing experiment-tree payload format, or an empty string."""
    normalized = relpath.replace("\\", "/")
    if normalized.startswith(".worklog/"):
        root_name = "workspace"
        after = normalized[len(".worklog/"):]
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

    if "trials" in parts:
        trial_index = parts.index("trials")
        if trial_index + 1 >= len(parts):
            return ""
        exp = "/".join(parts[:trial_index])
        trial = parts[trial_index + 1]
        file_start = trial_index + 2
    else:
        exp = parts[0]
        trial = ""
        file_start = 1

    cell = ""
    if file_start + 1 < len(parts) and parts[file_start] == "cells":
        cell = parts[file_start + 1]
        file_start += 2
    file_name = "/".join(parts[file_start:]) if file_start < len(parts) else ""
    label = exp.rsplit("/", 1)[-1] if exp else root_name
    return json.dumps(
        {"root": root_name, "exp": exp, "exp_label": label, "trial": trial, "cell": cell, "file": file_name},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def classify(path: Path, workspace: Path, *, category: Optional[str] = None, file_type: Optional[str] = None) -> Optional[dict]:
    """Return metadata for a supported regular file, or ``None`` for ignored data."""
    if not path.is_file():
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    if should_skip(path, stat.st_size):
        return None
    try:
        relative = str(path.resolve().relative_to(workspace.resolve())).replace("\\", "/")
    except ValueError:
        relative = str(path.resolve())
    detected_type = file_type or guess_type(relative)
    if detected_type not in FILE_TYPES:
        return None
    return {
        "path": relative,
        "category": category or guess_category(relative),
        "file_type": detected_type,
        "experiment_path": extract_experiment_path(relative),
        "created_at": __import__("datetime").datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "source_updated_at": str(stat.st_mtime_ns),
        "size_bytes": stat.st_size,
        "is_dir": False,
    }
