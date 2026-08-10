#!/usr/bin/env python3
"""D1组件 C4：研究主题目录布局合规检查（check_layout）。

check_topic() 返回违规字符串列表，空列表 = 合规。规则（与 ARCHITECT.md 目录硬约定一致）：
1. 主题顶层须有 PARAMS.md（参数游标表）。
2. 主题顶层不得有 rounds 之外的目录（轮次必须位于 rounds/ 下）。
3. 报告 .docx 必须放在主题顶层（rounds/ 内不得出现 .docx）。
4. .worklog 根不得有散落文件 latest-* / *.env / *.printed（集约进 paths.env）。
5. 每个轮次目录须有 manifest.json（配置快照契约）。

CLI: python check_layout.py <topic_dir> [--toollog <path>]；不合规退出码非 0。
无第三方依赖，仅标准库。
"""

import argparse
import os
import sys
from datetime import datetime, timezone

MODULE = "check_layout"
DEFAULT_TOOLLOG = os.path.join("event_layer", "toollog", "check_layout.log")

_toollog_path = None


def set_toollog_path(path):
    """显式指定 toollog 路径（模块无法确定 workspace 时使用）。"""
    global _toollog_path
    _toollog_path = path


def toollog_path():
    """toollog 解析顺序：set_toollog_path > 环境变量 EXPERIMENT_TOOLLOG > 默认相对路径。"""
    if _toollog_path:
        return _toollog_path
    env = os.environ.get("EXPERIMENT_TOOLLOG")
    return env if env else DEFAULT_TOOLLOG


def _log(level, msg):
    """眼（工具日志）：追加一行到 toollog。失败必带主题路径与违规详情。"""
    path = toollog_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s [%s] %s\n" % (
                datetime.now(timezone.utc).isoformat(timespec="seconds"), level, msg))
    except OSError as exc:
        print("[toollog-error] %s: %s" % (path, exc), file=sys.stderr)


def check_topic(topic_dir):
    """检查主题目录布局，返回违规字符串列表；空列表 = 合规。"""
    violations = []
    topic_dir = os.path.abspath(topic_dir)
    if not os.path.isdir(topic_dir):
        return ["主题目录不存在：%s" % topic_dir]

    if not os.path.isfile(os.path.join(topic_dir, "PARAMS.md")):
        violations.append("主题顶层缺少 PARAMS.md（参数游标表）")

    for name in sorted(os.listdir(topic_dir)):
        if os.path.isdir(os.path.join(topic_dir, name)) and name != "rounds":
            violations.append("主题顶层存在目录 %s，轮次目录必须位于 rounds/ 下" % name)

    for root, _dirs, files in os.walk(topic_dir):
        for fname in files:
            if fname.lower().endswith(".docx") and root != topic_dir:
                rel = os.path.relpath(os.path.join(root, fname), topic_dir)
                violations.append("报告 docx 必须放在主题顶层：发现 %s" % rel)

    worklog_root = os.path.dirname(topic_dir)
    if os.path.isdir(worklog_root):
        for name in sorted(os.listdir(worklog_root)):
            p = os.path.join(worklog_root, name)
            if os.path.isfile(p) and (name.startswith("latest-") or name.endswith((".env", ".printed"))):
                violations.append(".worklog 根存在散落文件 %s（禁止 latest-* / *.env / *.printed 散落）" % name)

    rounds_dir = os.path.join(topic_dir, "rounds")
    if os.path.isdir(rounds_dir):
        for name in sorted(os.listdir(rounds_dir)):
            rd = os.path.join(rounds_dir, name)
            if os.path.isdir(rd) and not os.path.isfile(os.path.join(rd, "manifest.json")):
                violations.append("轮次 %s 缺少 manifest.json（配置快照契约）" % name)

    return violations


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="检查研究主题目录布局是否合规（D1组件 C4）；不合规退出码为 1")
    ap.add_argument("topic_dir", help=".worklog/<主题>/ 目录")
    ap.add_argument("--toollog", help="toollog 路径（默认 event_layer/toollog/check_layout.log）")
    args = ap.parse_args(argv)

    if args.toollog:
        set_toollog_path(args.toollog)
    _log("INFO", "check_layout 开始：topic=%s" % args.topic_dir)
    violations = check_topic(args.topic_dir)
    for v in violations:
        print(v)
    if violations:
        _log("WARN", "check_layout topic=%s 不合规：%d条" % (args.topic_dir, len(violations)))
        return 1
    _log("INFO", "check_layout topic=%s 合规" % args.topic_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
