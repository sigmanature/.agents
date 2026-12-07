---
name: tmux-control
description: Drive a persistent interactive terminal held in tmux — read pane output, send commands with a sentinel and collect the exit code, detect password/QR login prompts, and watch long builds through a log file. Use when the agent must operate a user-owned terminal session (ssh / relay / clouddev build machine / long-running REPL), run build or flash commands there, or read what the terminal printed.
---

# 用 tmux 操控常驻终端

tmux 会话是"人和 agent 共用的终端"：用户在里面登录、保持状态，agent 用
`send-keys` 写、用 `capture-pane` 读。会话不会因为 agent 的工具调用结束而消失。

## 1. 先找到目标 pane

```bash
tmux ls
tmux list-panes -a -F '#{session_name}:#{window_index}.#{pane_index}  #{pane_current_command}  #{pane_width}x#{pane_height}  #{pane_title}'
```

拿 `session:window.pane`（如 `39:0.0`）当 target。`pane_current_command` 是 `ssh`
说明这格正在远程会话里，通常就是要操作的那格。

## 2. 读输出

```bash
tmux capture-pane -p -J -t 39:0.0 -S -120     # 最近 120 行，-J 拼回被折行的长行
tmux capture-pane -p -e -t 39:0.0 -S -40      # 保留 ANSI（看颜色/进度条时用）
```

注意：

- `-S -N` 的回滚行数受会话创建时的 `history-limit` 限制（默认 2000）。长构建的
  早期日志会被刷掉，**别依赖回滚**，让它 `tee` 到文件（见第 6 节）。
- capture 出来是空的不代表会话死了：远端 `clear`、刚登录重绘、或密码提示都会让
  屏幕暂时全空。先看 `#{pane_current_command}` 和连接状态再判断。
- `cat -A` 会把行尾显示成 `$`，别把 `$` 当成 shell 提示符。

## 3. 执行一条命令（哨兵协议）

不要只发命令然后猜。用 START/DONE 两个哨兵把输出夹出来，并拿到退出码：

```bash
id=$$_$(date +%s%N | tail -c 7)
tmux send-keys -t 39:0.0 "echo __TMUX_START_$id__" Enter
tmux send-keys -t 39:0.0 "<你的命令>" Enter
tmux send-keys -t 39:0.0 "echo __TMUX_DONE_$id__ rc=\$?" Enter
# 轮询 capture，直到 DONE 哨兵出现（例如每 0.3 s，最多 60 s）
tmux capture-pane -p -J -t 39:0.0 -S -300
```

提取规则：取**最后一个** START 哨兵之后、DONE 哨兵之前的行，去掉命令回显行。
`rc=` 后面就是退出码。

也可以直接用本 skill 的脚本：

```bash
~/.agents/skills/tmux-control/scripts/tmux_exec.sh 39:0.0 'ls -l /home/docker' 60
```

脚本会打印 START 与 DONE 之间的输出，最后一行是 `rc=N`。

## 4. 发送的细节

- **一行一条**：`send-keys` 不会处理多行。多行命令拆开发，或写成临时脚本再执行。
- `Enter` 要单独发：`tmux send-keys -t T 'cmd' Enter`。
- 含特殊字符（引号、`$`、`!`）时先想清楚是谁在解析：`send-keys` 是把字符串交给
  shell。要完全字面量发送用 `tmux send-keys -l -t T 'raw text'`，然后单独发 `Enter`。
- 中断：`tmux send-keys -t T C-c`；确认提示符回来了再继续。

## 5. 先判断"能不能敲"

发命令前用最后一屏做一次状态检查：

- **正常**：最后一行是 shell 提示符，如 `docker@:~$`、`user@host:~#`、`$`。
- **登录/密码/扫码中**：出现 `password:`、`Password:`、`Your [EMAIL] password`、
  二维码区块、`relay-shell>`、`[Usage]`、`扫码`。这时**不要发任何字符**——键盘会被
  当成密码或菜单输入。停下来，让用户完成登录，再重新 capture。
- **TUI/分页器**：`less`、`vim`、`top` 之类。先 `q` 退出或另开窗口，不要在 TUI 里
  发 shell 命令。

## 6. 长任务（构建、刷机、压测）

不要让一次工具调用阻塞几十分钟，也不要靠 capture 轮询屏幕：

```bash
tmux send-keys -t T 'cd /path && make ... 2>&1 | tee ~/build_$(date +%H%M).log' Enter
# 之后用文件看进度
tail -n 40 ~/build_1030.log
```

把日志落到文件后，随时可以 `tail`/`grep`，也不会被 tmux 回滚上限截断。命令结束时
可以在末尾追加 `; echo __BUILD_DONE__ rc=$?`，用 grep 文件判断完成。

## 7. 安全边界

- 不往密码/扫码界面发任何按键；不替用户输入密码。
- 破坏性命令（`rm -rf`、格式化、刷机）先说明再执行，除非用户已明确要求。
- 不要 kill 不是自己创建的会话；不要在 TUI 活跃时 `resize-pane`。
- 用户可能同时在用这个终端：发命令前看最后一行是不是空闲提示符。

## 8. 常见故障对照

| 现象 | 原因 | 处理 |
|---|---|---|
| capture 全空，pane 仍是 `ssh` | 远端清屏 / 密码提示 / 刚重连 | 看连接与进程，问用户当前屏幕内容，别盲发 |
| 发了字符没有回显 | 远端 `-echo`（密码/TUI/raw 模式） | 停止输入，确认状态 |
| 命令回显出现但无输出 | 命令还没跑完，或输出被分页器接管 | 等 DONE 哨兵；检查是否进了 `less` |
| 长行被折断 | pane 宽度限制 | capture 加 `-J` |
| 早期日志找不到 | `history-limit` 用完 | 改用 `tee` 落文件 |
