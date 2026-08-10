#!/usr/bin/env python3
"""provenance.py — 溯源写入（D3, C6）

write_provenance(round_dir, generator_script, params_md, kernel_tree=None, toollog_path=None) -> str
    在 round_dir 写 provenance.json，返回其路径。
    kernel diff 采集两分支：
      - kernel_tree 有未提交改动 -> 存 round_dir/kernel.diff，
        记 {"type": "working_tree", "base_commit": HEAD, "file": "kernel.diff"}
      - 已提交（HEAD 存在）-> 记 kernel_commit={hash, message}
      两者同时成立则都记；kernel_tree 为 None 或不是 git 仓库则跳过 diff/commit 字段。
    另记 generator_script 路径+sha256、experiment_lib sha256、params_source 路径+sha256、created_at。
    Python3 stdlib only，无第三方依赖。诊断信息写 toollog。
"""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

TOOLLOG_DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "event_layer", "toollog", "provenance.log",
)


def _log(toollog_path, msg):
    line = "%s %s\n" % (datetime.datetime.now().astimezone().isoformat(timespec="seconds"), msg)
    try:
        if toollog_path:
            os.makedirs(os.path.dirname(toollog_path), exist_ok=True)
            with open(toollog_path, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)
    except OSError as e:
        sys.stderr.write("provenance.py: toollog 写入失败 %s: %s\n" % (toollog_path, e))


def _sha256(path, toollog_path=None):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError as e:
        _log(toollog_path, "provenance.py: sha256 失败 %s: %s" % (path, e))
        return None


def _git(repo, *args, strip=True):
    try:
        r = subprocess.run(["git", "-C", repo] + list(args),
                           capture_output=True, text=True, timeout=30)
        out = r.stdout.strip() if strip else r.stdout
        return r.returncode, out, r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)


def _kernel_info(round_dir, kernel_tree, toollog_path):
    """返回 provenance 的 kernel 字段 dict。无 kernel_tree / 非 git 仓库 -> {}（跳过 diff 字段）。"""
    if not kernel_tree or not os.path.isdir(kernel_tree):
        return {}
    rc, head_hash, err = _git(kernel_tree, "rev-parse", "HEAD")
    if rc != 0 or not head_hash:
        _log(toollog_path, "provenance.py: %s 不是 git 仓库或 HEAD 不存在: %s" % (kernel_tree, err))
        return {}

    info = {}
    rc_st, status, _ = _git(kernel_tree, "status", "--porcelain")
    has_uncommitted = rc_st == 0 and bool(status)
    if has_uncommitted:
        rc, diff_text, err = _git(kernel_tree, "diff", strip=False)
        if rc == 0:
            diff_path = os.path.join(round_dir, "kernel.diff")
            try:
                with open(diff_path, "w") as f:
                    f.write(diff_text)
                info["diff"] = {"type": "working_tree", "base_commit": head_hash, "file": "kernel.diff"}
                _log(toollog_path, "provenance.py: 未提交改动已采集 -> %s (base=%s)" % (diff_path, head_hash))
            except OSError as e:
                _log(toollog_path, "provenance.py: 写 kernel.diff 失败 %s: %s" % (diff_path, e))
        else:
            _log(toollog_path, "provenance.py: git diff 失败 %s: %s" % (kernel_tree, err))
    else:
        _log(toollog_path, "provenance.py: 无未提交改动（status rc=%s）" % rc_st)

    rc_msg, msg, _ = _git(kernel_tree, "log", "-1", "--format=%s")
    info["kernel_commit"] = {
        "hash": head_hash,
        "message": msg if rc_msg == 0 else "",
    }
    return info


def write_provenance(round_dir, generator_script, params_md, kernel_tree=None, toollog_path=None):
    toollog_path = toollog_path or TOOLLOG_DEFAULT
    _log(toollog_path, "write_provenance round_dir=%s generator=%s params=%s kernel_tree=%s"
         % (round_dir, generator_script, params_md, kernel_tree))
    os.makedirs(round_dir, exist_ok=True)

    prov = {}
    prov["generator_script"] = {
        "path": generator_script,
        "sha256": _sha256(generator_script, toollog_path) if generator_script else None,
    }
    exp_lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "experiment_lib.sh")
    if os.path.isfile(exp_lib):
        prov["experiment_lib"] = {"path": exp_lib, "sha256": _sha256(exp_lib, toollog_path)}
    else:
        prov["experiment_lib"] = None
        _log(toollog_path, "provenance.py: experiment_lib.sh 尚未交付（D2），记 null: %s" % exp_lib)
    if params_md and os.path.isfile(params_md):
        prov["params_source"] = {"path": params_md, "sha256": _sha256(params_md, toollog_path)}
    elif params_md:
        prov["params_source"] = {"path": params_md, "sha256": None}
        _log(toollog_path, "provenance.py: params_md 文件不存在（路径仍记录，sha 为 null）: %s" % params_md)
    else:
        prov["params_source"] = None
    prov["created_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

    kinfo = _kernel_info(round_dir, kernel_tree, toollog_path)
    prov.update(kinfo)

    out = os.path.join(round_dir, "provenance.json")
    try:
        with open(out, "w") as f:
            json.dump(prov, f, indent=2, ensure_ascii=False)
    except OSError as e:
        _log(toollog_path, "provenance.py: 写 %s 失败: %s" % (out, e))
        raise
    _log(toollog_path, "provenance.py: 已写 %s" % out)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="写轮次溯源 provenance.json")
    p.add_argument("--round-dir", required=True, help="轮次目录（写入 provenance.json）")
    p.add_argument("--generator", required=True, help="生成脚本路径（记路径+sha256）")
    p.add_argument("--params", help="PARAMS.md 路径（记路径+sha256）")
    p.add_argument("--kernel-tree", help="内核 git 仓库路径（采集 diff/commit）")
    p.add_argument("--toollog", help="toollog 路径（默认 skill 的 event_layer/toollog/provenance.log）")
    args = p.parse_args(argv)
    out = write_provenance(args.round_dir, args.generator, args.params,
                           kernel_tree=args.kernel_tree, toollog_path=args.toollog)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
