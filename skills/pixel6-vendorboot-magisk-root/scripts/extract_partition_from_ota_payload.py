#!/usr/bin/env python3
"""Extract one full-payload partition image from an Android A/B OTA zip.

This is intentionally small and dependency-light for Pixel workflows where the
OTA only contains payload.bin and the needed partition is small enough to write
locally, such as vendor_boot.img.
"""

from __future__ import annotations

import argparse
import bz2
import hashlib
import lzma
import os
import sys
from pathlib import Path


def add_update_engine_scripts(path: str | None) -> None:
    if not path:
        candidates = [
            Path.home() / "learn_os/android17/system/update_engine/scripts",
            Path.cwd() / "system/update_engine/scripts",
        ]
        for candidate in candidates:
            if (candidate / "update_payload/payload.py").exists():
                path = str(candidate)
                break
    if not path:
        raise SystemExit("ERROR: provide --update-engine-scripts path containing update_payload/payload.py")
    root = Path(path).expanduser().resolve()
    if not (root / "update_payload/payload.py").exists():
        raise SystemExit(f"ERROR: update_payload/payload.py not found under {root}")
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "update_payload"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ota", required=True, help="Android A/B OTA zip containing payload.bin")
    parser.add_argument("--partition", required=True, help="Partition name, e.g. vendor_boot")
    parser.add_argument("--out", required=True, help="Output image path")
    parser.add_argument("--update-engine-scripts", default=None, help="Path to AOSP system/update_engine/scripts")
    args = parser.parse_args()

    add_update_engine_scripts(args.update_engine_scripts)

    from update_payload.payload import Payload  # pylint: disable=import-error,import-outside-toplevel
    from update_payload import common  # pylint: disable=import-error,import-outside-toplevel

    ota = str(Path(args.ota).expanduser().resolve())
    out_path = Path(args.out).expanduser().resolve()
    payload = Payload(ota)
    block_size = payload.manifest.block_size or 4096

    partition = next((part for part in payload.manifest.partitions if part.partition_name == args.partition), None)
    if partition is None:
        names = ", ".join(part.partition_name for part in payload.manifest.partitions)
        raise SystemExit(f"ERROR: partition {args.partition!r} not found; available: {names}")

    size = partition.new_partition_info.size
    expected_hash = partition.new_partition_info.hash
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("wb") as out_file:
        out_file.truncate(size)
        for index, op in enumerate(partition.operations):
            op_name = common.OpType.NAMES.get(op.type, str(op.type))
            data = b""
            if op.data_length:
                data = payload.ReadDataBlob(op.data_offset, op.data_length)
                if op.data_sha256_hash and hashlib.sha256(data).digest() != op.data_sha256_hash:
                    raise RuntimeError(f"op {index} data hash mismatch")

            if op.type == common.OpType.REPLACE:
                blob = data
            elif op.type == common.OpType.REPLACE_XZ:
                blob = lzma.decompress(data)
            elif op.type == common.OpType.REPLACE_BZ:
                blob = bz2.decompress(data)
            elif op.type == common.OpType.ZERO:
                blob = None
            else:
                raise RuntimeError(f"unsupported op {index} type {op_name}; this helper expects a full payload")

            if blob is None:
                for extent in op.dst_extents:
                    out_file.seek(extent.start_block * block_size)
                    out_file.write(b"\0" * (extent.num_blocks * block_size))
                print(f"op {index:03d} {op_name}")
                continue

            total = sum(extent.num_blocks * block_size for extent in op.dst_extents)
            if len(blob) != total:
                raise RuntimeError(f"op {index} {op_name} decompressed {len(blob)} bytes, expected {total}")
            cursor = 0
            for extent in op.dst_extents:
                length = extent.num_blocks * block_size
                out_file.seek(extent.start_block * block_size)
                out_file.write(blob[cursor:cursor + length])
                cursor += length
            print(f"op {index:03d} {op_name} -> {total} bytes")

    actual_hash = hashlib.sha256(out_path.read_bytes()).digest()
    print(f"size {out_path.stat().st_size}")
    print(f"sha256 {actual_hash.hex()}")
    print(f"expected {expected_hash.hex()}")
    if actual_hash != expected_hash:
        raise SystemExit("ERROR: extracted partition hash mismatch")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
