#!/usr/bin/env bash
# 在 tmux pane 里执行一条命令，用 START/DONE 哨兵夹出输出和退出码。
#
# usage: tmux_exec.sh <session:window.pane> <command...> [timeout_s]
#   tmux_exec.sh 39:0.0 'ls -l /home/docker' 60
#   tmux_exec.sh 39:0.0 'make -j32' 1800
#
# 输出：命令的 stdout/stderr（START 与 DONE 之间），最后一行 `rc=N`。
# 超时返回 124，并打印最后 40 行便于判断卡在哪。
#
# 注意：tty 会把发进去的三行立即回显（含 echo __TMUX_DONE__ 这一行本身），
# 所以哨兵匹配必须用"整行锚定"，不能用 substring，否则会撞上回显行。
set -u

target=${1:-}
[ -n "$target" ] || { echo "usage: tmux_exec.sh <target> <command> [timeout_s]" >&2; exit 2; }
shift || true
[ $# -ge 1 ] || { echo "usage: tmux_exec.sh <target> <command> [timeout_s]" >&2; exit 2; }

timeout=60
if [ $# -ge 2 ] && [[ ${!#} =~ ^[0-9]+$ ]]; then
    timeout=${!#}
    set -- "${@:1:$#-1}"
fi
cmd=$*

tmux has-session -t "${target%%:*}" 2>/dev/null || {
    echo "no such tmux session: ${target%%:*}" >&2; exit 2;
}

id="$$_$(date +%s%N | tail -c 7)"
start="__TMUX_START_${id}__"
done_="__TMUX_DONE_${id}__"

# 1) 起哨兵 2) 命令 3) 收哨兵（rc 是命令的退出码）
tmux send-keys -t "$target" "echo $start" Enter
tmux send-keys -t "$target" "$cmd" Enter
tmux send-keys -t "$target" "echo $done_ rc=\$?" Enter

deadline=$((SECONDS + timeout))
found=0
while [ $SECONDS -lt $deadline ]; do
    # 只认"以哨兵开头"的结果行，避免被 shell 回显的 echo 命令骗过
    if tmux capture-pane -p -J -t "$target" -S -2000 2>/dev/null \
        | grep -qE "^${done_} rc=[0-9-]+$"; then
        found=1
        break
    fi
    sleep 0.3
done

capture=$(tmux capture-pane -p -J -t "$target" -S -2000 2>/dev/null)

if [ "$found" -eq 0 ]; then
    echo "[tmux_exec] timeout after ${timeout}s; last 40 lines:" >&2
    printf '%s\n' "$capture" | tail -40 >&2
    exit 124
fi

# 取最后一个 START 结果行到 DONE 结果行之间的内容
out=$(
    printf '%s\n' "$capture" | awk -v s="$start" -v d="$done_" '
        $0 == s { buf = ""; got = 1; next }
        got && index($0, d " rc=") == 1 { printf "%s", buf; exit }
        got { buf = buf $0 "\n" }
    ' | sed 's/\x1b\[[0-9;?]*[a-zA-Z]//g'
)

rcval=$(
    printf '%s\n' "$capture" | grep -E "^${done_} rc=[0-9-]+$" | tail -1 | sed 's/.*rc=//'
)
[ -n "${rcval:-}" ] || rcval="?"

if [ -n "$out" ]; then
    printf '%s\n' "$out" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}'
fi
printf 'rc=%s\n' "$rcval"
exit 0
