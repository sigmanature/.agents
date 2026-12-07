#!/usr/bin/env bash
# 把 external/bcc 切换/下载到指定分支（默认 vela-dev）。
#
# 用户最终体验：
#   在 AOSP 代码树里，告诉脚本"仓库地址 + 分支"，脚本自动判断 external/bcc
#   当前是"已有 repo 检出的树"还是"全新目录"，分别用加 remote 切分支，或者
#   clone 到正确位置这两种方式处理，不需要用户记两套命令。
#
# 用法：
#   fetch_bcc_repo.sh --tree /home/docker/p3/vendor \
#                      --remote git@git.n.xiaomi.com:lipengfei28/bcc.git \
#                      --branch vela-dev
#
# 注意（高风险操作，脚本会在执行前打印即将做的事并等待确认，除非传 --yes）：
#   - 情况 A（external/bcc 已是 repo 检出的树）：会在该目录里新增一个 git
#     remote 并做 checkout -B，这会改变当前分支指向，不会删除任何文件。
#   - 情况 B（external/bcc 不存在或不是 git 仓库）：若目录已存在，会先把它
#     重命名为 external/bcc.orig（不会删除），再 clone 到 external/bcc。
set -u
SELF="$(basename "$0")"
log()  { echo "[$SELF] $*" >&2; }
die()  { echo "[$SELF][ERROR] $*" >&2; exit 1; }

TREE=""
REMOTE=""
BRANCH="vela-dev"
ASSUME_YES=0

while [ $# -gt 0 ]; do
	case "$1" in
	--tree) TREE="$2"; shift 2 ;;
	--remote) REMOTE="$2"; shift 2 ;;
	--branch) BRANCH="$2"; shift 2 ;;
	--yes) ASSUME_YES=1; shift ;;
	-h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
	*) die "未知参数: $1" ;;
	esac
done

[ -n "$TREE" ] || die "必须指定 --tree <AOSP代码树根目录>"
[ -n "$REMOTE" ] || die "必须指定 --remote <git仓库地址，必须是 ssh 地址>"
case "$REMOTE" in
	http://*|https://*)
		die "必须用 SSH 地址（git@...），HTTPS 地址需要 access token，会被拒绝: $REMOTE" ;;
esac

BCC_DIR="$TREE/external/bcc"

log "检查 SSH key 是否可用 ..."
HOST_PART="${REMOTE#git@}"; HOST_PART="${HOST_PART%%:*}"
if [ -n "$HOST_PART" ]; then
	if ! ssh -T -o BatchMode=yes -o ConnectTimeout=5 "git@${HOST_PART}" 2>&1 | grep -qiE "welcome|successfully authenticated"; then
		log "警告：ssh -T git@${HOST_PART} 没有返回预期的欢迎信息，key 可能没配好或网络不通（代理记得先 unset https_proxy）"
	fi
fi

if [ -d "$BCC_DIR/.git" ]; then
	log "情况A：$BCC_DIR 已是 git 仓库，加 remote 并切分支"
	log "将执行："
	log "  cd $BCC_DIR"
	log "  git remote add tasktime-build-src $REMOTE   (已存在则跳过)"
	log "  git fetch tasktime-build-src"
	log "  git checkout -B $BRANCH tasktime-build-src/$BRANCH"
	if [ "$ASSUME_YES" != 1 ]; then
		read -r -p "确认执行以上操作？会改变 $BCC_DIR 当前分支指向 [y/N] " ans
		[ "$ans" = "y" ] || [ "$ans" = "Y" ] || die "用户取消"
	fi
	cd "$BCC_DIR" || die "无法进入 $BCC_DIR"
	if ! git remote get-url tasktime-build-src >/dev/null 2>&1; then
		git remote add tasktime-build-src "$REMOTE" || die "git remote add 失败"
	fi
	git fetch tasktime-build-src || die "git fetch 失败"
	git checkout -B "$BRANCH" "tasktime-build-src/$BRANCH" || die "git checkout -B 失败"
	log "切换完成，当前 HEAD："
	git log --oneline -1
else
	log "情况B：$BCC_DIR 不是已有 git 仓库，走全新 clone 流程"
	if [ -e "$BCC_DIR" ]; then
		log "将执行： mv $BCC_DIR ${BCC_DIR}.orig  (不删除，只是挪开)"
		if [ "$ASSUME_YES" != 1 ]; then
			read -r -p "确认把现有 $BCC_DIR 挪到 ${BCC_DIR}.orig ？ [y/N] " ans
			[ "$ans" = "y" ] || [ "$ans" = "Y" ] || die "用户取消"
		fi
		[ -e "${BCC_DIR}.orig" ] && die "${BCC_DIR}.orig 已存在，先手动处理避免覆盖"
		mv "$BCC_DIR" "${BCC_DIR}.orig" || die "mv 失败"
	fi
	log "clone -b $BRANCH $REMOTE $BCC_DIR"
	git clone -b "$BRANCH" "$REMOTE" "$BCC_DIR" || die "git clone 失败"
	log "clone 完成，当前 HEAD："
	git -C "$BCC_DIR" log --oneline -1
fi
