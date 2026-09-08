---
name: SHELL
match: ["*.sh", "*.bash", "*.zsh", "**/scripts/*", "**/hooks/*"]
---

## Shell/Bash 场景规范

1. 顶部 `#!/usr/bin/env bash` + `set -euo pipefail`(如需容忍失败的步骤须显式处理)。
2. 本场景特别解读"配置与脚本分离": 参数统一放顶部 CONFIG 区或独立 .env/conf 文件,
   不得在函数体内散布变量赋值。
3. DEBUG: 调试开关常量 `DEBUG=1` 或 `DEBUG_DRY_RUN=1`; 末尾必须提供
   `--cleanup`/`clean_up()` 一键删除调试残留(临时文件、目录、配置)。
4. 引号铁律: 所有 `${VAR}` 必须 `"${VAR}"`; 路径含空格/中文/负号要防护。
5. 命令失败可见: `|| { echo "xxx failed" >&2; exit 1; }` 或等价; 禁止 `2>/dev/null`
   吞错后继续跑(确需静默须注释理由)。
6. 本机/设备上下文: adb 目标设备在切换前检查 `adb get-state`; 与串口/端口交互
   要防端口占用与超时; 涉及 `pkill`/`killall` 必须精确匹配, 禁止模糊 kill。
7. 幂等: 临时路径用 `mktemp -d` + trap 清理; 覆盖前先备份。
