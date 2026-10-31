#!/usr/bin/env bash
# bcc libbpf-tools AOSP 编译脚本
#
# 用户最终体验：
#   在 AOSP 代码树的任意位置，运行一条命令，指定"要编哪个/哪些工具"，
#   脚本自动完成：source envsetup → lunch → 铺 BOLT 占位配置 → 必要时让
#   soong 生成 ninja 规则 → 用 ninja 直接编译指定产物 → 把编好的二进制
#   收集到一个目录方便 adb push。中间那些"预期会报错但其实是正常的"步骤
#   （SOONG_ONLY 生成规则那一步）由脚本自己判断并吞掉，用户只看到最终
#   的成功/失败结果和产物列表。
#
# 用法：
#   build_bcc_tools.sh --tree /home/docker/p3/vendor \
#                       --lunch miodm_pudding-feature_cn-userdebug \
#                       --tool mem_use
#
#   build_bcc_tools.sh --tree /home/docker/p3/vendor \
#                       --lunch miodm_pudding-feature_cn-userdebug \
#                       --all --out /tmp/bcc_bin
#
# 必须的参数：
#   --tree   AOSP 代码树根目录（source build/envsetup.sh 时所在目录）
#   --lunch  lunch target，例如 miodm_pudding-feature_cn-userdebug
#
# 编译目标（三者之一，必须指定）：
#   --tool NAME      编译单个工具，可重复传多次编多个
#   --all             编译 external/bcc/libbpf-tools 下探测到的全部工具
#   --gen-rules-only  只执行"让 soong 生成 ninja 规则"这一步，不编译
#
# 可选参数：
#   --out DIR         编译产物的收集目录（默认不收集，只打印产物路径）
#   --force-gen-rules  即使看起来规则是新的，也强制重新跑 SOONG_ONLY 生成
#   --jobs N          传给 ninja 的 -j 参数，默认 nproc
#   -v/--verbose      打印每一步执行的完整命令
#
# 退出码：0=成功；非0=失败，并在 stderr 给出是哪一步失败、原始报错摘录。

set -u
SELF="$(basename "$0")"

TREE=""
LUNCH_TARGET=""
TOOLS=()
DO_ALL=0
GEN_ONLY=0
COLLECT_OUT_DIR=""
FORCE_GEN=0
JOBS="$(nproc 2>/dev/null || echo 4)"
VERBOSE=0

log()  { echo "[$SELF] $*" >&2; }
vlog() { [ "$VERBOSE" = 1 ] && echo "[$SELF][v] $*" >&2 || true; }
die()  { echo "[$SELF][ERROR] $*" >&2; exit 1; }

usage() {
	sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
	case "$1" in
	--tree) TREE="$2"; shift 2 ;;
	--lunch) LUNCH_TARGET="$2"; shift 2 ;;
	--tool) TOOLS+=("$2"); shift 2 ;;
	--all) DO_ALL=1; shift ;;
	--gen-rules-only) GEN_ONLY=1; shift ;;
	--out) COLLECT_OUT_DIR="$2"; shift 2 ;;
	--force-gen-rules) FORCE_GEN=1; shift ;;
	--jobs) JOBS="$2"; shift 2 ;;
	-v|--verbose) VERBOSE=1; shift ;;
	-h|--help) usage; exit 0 ;;
	*) die "未知参数: $1 (用 -h 查看用法)" ;;
	esac
done

[ -n "$TREE" ] || die "必须指定 --tree <AOSP代码树根目录>"
[ -n "$LUNCH_TARGET" ] || die "必须指定 --lunch <lunch target>"
[ -d "$TREE" ] || die "--tree 目录不存在: $TREE"
[ -f "$TREE/build/envsetup.sh" ] || die "--tree 不是合法的 AOSP 代码树根目录(缺 build/envsetup.sh): $TREE"

if [ "$GEN_ONLY" = 0 ] && [ "${#TOOLS[@]}" -eq 0 ] && [ "$DO_ALL" = 0 ]; then
	die "必须指定 --tool NAME（可多次）或 --all 或 --gen-rules-only"
fi

NINJA="$TREE/prebuilts/build-tools/linux-x86/bin/ninja"
[ -x "$NINJA" ] || die "找不到树内 ninja: $NINJA"

BCC_DIR="$TREE/external/bcc/libbpf-tools"
[ -d "$BCC_DIR" ] || die "找不到 external/bcc/libbpf-tools，代码树里 bcc 仓库还没放好: $BCC_DIR"

# ---------------------------------------------------------------------------
# 第1步：source envsetup + lunch。
# 必须在同一个脚本/子shell里完成后续所有步骤，因为这些环境变量和 shell 函数
# 不会跨进程继承；这正是用户笔记里反复强调"不能换终端窗口"的原因。
# ---------------------------------------------------------------------------
log "进入代码树: $TREE"
cd "$TREE" || die "无法进入代码树目录"

log "source build/envsetup.sh ..."
# envsetup.sh 会打印大量 "正常但吓人" 的输出（符号链接警告/代理 407 等），
# 一律吞掉到日志文件，只在失败时回显。
ENVSETUP_LOG="$(mktemp)"
# shellcheck disable=SC1091
if ! source build/envsetup.sh > "$ENVSETUP_LOG" 2>&1; then
	log "envsetup.sh 输出（失败时的完整内容）："
	cat "$ENVSETUP_LOG" >&2
	rm -f "$ENVSETUP_LOG"
	die "source build/envsetup.sh 失败"
fi
rm -f "$ENVSETUP_LOG"

# 注意：$ANDROID_BUILD_TOP 是在 lunch 内部（set_stuff_for_environment）才被
# 设置的，source envsetup.sh 本身不设置它。这里只能先确认 lunch 这个 shell
# 函数确实已经加载成功。
if ! type -t lunch | grep -q function; then
	die "source build/envsetup.sh 后 'lunch' 不是一个 shell 函数，说明 source 没有在当前 shell 生效（检查是否误用了 bash build/envsetup.sh）"
fi
log "envsetup OK (lunch 函数已加载)"

log "lunch $LUNCH_TARGET ..."
LUNCH_LOG="$(mktemp)"
if ! lunch "$LUNCH_TARGET" > "$LUNCH_LOG" 2>&1; then
	cat "$LUNCH_LOG" >&2
	rm -f "$LUNCH_LOG"
	die "lunch $LUNCH_TARGET 失败"
fi
vlog "lunch 输出:"; [ "$VERBOSE" = 1 ] && cat "$LUNCH_LOG" >&2
rm -f "$LUNCH_LOG"

if [ -z "${TARGET_PRODUCT:-}" ]; then
	die "lunch 后 \$TARGET_PRODUCT 为空，lunch target 可能不存在: $LUNCH_TARGET"
fi
if [ -z "${ANDROID_BUILD_TOP:-}" ]; then
	die "lunch 后 \$ANDROID_BUILD_TOP 仍为空，lunch 可能没有正确完成"
fi
if [ "$(readlink -f "$ANDROID_BUILD_TOP")" != "$(readlink -f "$TREE")" ]; then
	die "ANDROID_BUILD_TOP=$ANDROID_BUILD_TOP 与 --tree=$TREE 不一致，可能传错了代码树目录"
fi
log "lunch OK, TARGET_PRODUCT=$TARGET_PRODUCT TARGET_BUILD_VARIANT=${TARGET_BUILD_VARIANT:-?} ANDROID_BUILD_TOP=$ANDROID_BUILD_TOP"

# ---------------------------------------------------------------------------
# 第2步：铺一份 BOLT 占位配置（幂等，已存在就跳过）。
# 这是 SOONG_ONLY 模式下的已知坑：bolt_profiles.json 平时由 make 流程铺出来，
# SOONG_ONLY 模式没人铺，开了 bolt:true 的模块在分析阶段会直接报错退出。
# ---------------------------------------------------------------------------
BOLT_JSON="out/toolchain/pgo-profiles/bolt/bolt_profiles.json"
if [ -f "$BOLT_JSON" ]; then
	log "BOLT 占位配置已存在，跳过: $BOLT_JSON"
elif [ ! -d toolchain/pgo-profiles/bolt ]; then
	log "树内没有 toolchain/pgo-profiles/bolt 模板目录，说明这棵树不需要 BOLT 占位配置，跳过"
else
	log "铺 BOLT 占位配置 ..."
	mkdir -p out/toolchain/pgo-profiles || die "创建 out/toolchain/pgo-profiles 失败"
	cp -r toolchain/pgo-profiles/bolt out/toolchain/pgo-profiles/ \
		|| die "拷贝 BOLT 占位配置失败"
	[ -f "$BOLT_JSON" ] || die "拷贝后仍未找到 $BOLT_JSON，铺 BOLT 配置失败"
	log "BOLT 占位配置已铺好"
fi

# ---------------------------------------------------------------------------
# 第3步：必要时让 soong 生成 ninja 编译规则（SOONG_ONLY=true m <任意模块名>）。
# 这一步必然以报错结束（kati 阶段的 "multiple rules generate ..." 错误），
# 只要在那之前没有出现 "error:" 开头的行，就认为规则生成成功。
#
# 幂等判断：用 stamp 文件而不是 ninja 文件 mtime。soong_build 被中断时会把
# build.<product>.ninja 写成半截（mtime 很新但内容截断），只看 mtime 会误判。
# stamp 只在下面判定“规则生成成功”之后 touch，改过 Android.bp 后自然过期。
# ---------------------------------------------------------------------------
COMBINED_NINJA="out/combined-${TARGET_PRODUCT}.ninja"
RULES_STAMP="out/soong/.bcc_libbpf_rules.ok"
NEED_GEN=1
if [ "$FORCE_GEN" = 0 ] && [ -f "$COMBINED_NINJA" ] && [ -f "$RULES_STAMP" ] &&
	[ "$RULES_STAMP" -nt "$BCC_DIR/Android.bp" ] && [ "$RULES_STAMP" -nt "$COMBINED_NINJA" ]; then
	NEED_GEN=0
	log "编译规则已完整生成且未过期（$RULES_STAMP 比 $BCC_DIR/Android.bp 新），跳过规则生成"
fi

if [ "$NEED_GEN" = 1 ]; then
	log "让 soong 生成编译规则（SOONG_ONLY=true m mem_use），这一步预计耗时 4-5 分钟 ..."
	log "注意：这一步最后一定会打印 'ninja failed with: exit status 1'，这是正常的，脚本会自动判断是否真的失败"
	GEN_LOG="$(mktemp)"
	# 用任意一个已有模块名触发规则生成；不是要编译它。
	SOONG_ONLY=true m mem_use > "$GEN_LOG" 2>&1
	if grep -qE '^error:' "$GEN_LOG"; then
		log "规则生成阶段出现了真实的 error:，完整日志如下："
		cat "$GEN_LOG" >&2
		rm -f "$GEN_LOG"
		die "SOONG_ONLY 生成规则失败（看到 error: 开头的行，不是预期的收尾报错）"
	fi
	if ! grep -qE "ninja failed with|ninja: build stopped" "$GEN_LOG"; then
		log "没有看到预期的收尾报错（ninja failed with / build stopped），可能规则没有生成完整，完整日志如下："
		cat "$GEN_LOG" >&2
		rm -f "$GEN_LOG"
		die "SOONG_ONLY 生成规则结果不符合预期"
	fi
	rm -f "$GEN_LOG"
	[ -f "$COMBINED_NINJA" ] || die "规则生成后仍未找到 $COMBINED_NINJA"
	touch "$RULES_STAMP" || die "写入规则 stamp 失败: $RULES_STAMP"
	log "编译规则生成完成: $COMBINED_NINJA"
fi

if [ "$GEN_ONLY" = 1 ]; then
	log "仅生成规则模式(--gen-rules-only)，到此结束"
	exit 0
fi

# ---------------------------------------------------------------------------
# 第4步：确定要编译的目标路径列表。
# ninja 不认模块名，只认 out/soong/.intermediates/... 下的具体路径，所以要
# 从已生成的 build.$TARGET_PRODUCT.*.ninja 里把路径捞出来。
# parse_symbol / parse_dbg_fun 这两个工具在 elf/ 子目录下，路径多一层。
# ---------------------------------------------------------------------------
ARCH_DIR_PATTERN='android[a-z0-9_.-]*'
discover_target_path() {
	local tool="$1"
	local hit
	# shellcheck disable=SC2086
	hit=$(grep -hoE "out/soong/\.intermediates/external/bcc/libbpf-tools/(elf/)?${tool}/${ARCH_DIR_PATTERN}/unstripped/${tool}" \
		out/soong/build."${TARGET_PRODUCT}".*.ninja 2>/dev/null \
		| sed 's#/unstripped/#/#' | sort -u | head -1)
	echo "$hit"
}

TARGET_PATHS=()
if [ "$DO_ALL" = 1 ]; then
	log "自动发现 external/bcc/libbpf-tools 下的全部产物路径 ..."
	mapfile -t TARGET_PATHS < <(
		grep -hoE "out/soong/\.intermediates/external/bcc/libbpf-tools/[a-z_/]*/${ARCH_DIR_PATTERN}/unstripped/[a-z_]*" \
			out/soong/build."${TARGET_PRODUCT}".*.ninja 2>/dev/null \
			| sed 's#/unstripped/#/#' | sort -u
	)
	[ "${#TARGET_PATHS[@]}" -gt 0 ] || die "没有发现任何 libbpf-tools 产物路径，规则生成可能不完整"
	log "发现 ${#TARGET_PATHS[@]} 个产物路径"
else
	for tool in "${TOOLS[@]}"; do
		path="$(discover_target_path "$tool")"
		if [ -z "$path" ]; then
			die "没有在编译规则里找到工具 '$tool' 的产物路径，检查：1) 工具名是否正确 2) Android.bp 是否已包含该模块 3) 是否需要 --force-gen-rules 重新生成规则"
		fi
		TARGET_PATHS+=("$path")
	done
fi

# ---------------------------------------------------------------------------
# 第5步：ninja 编译。
# 固定使用 -f out/combined-xxx.ninja（直接指 build.xxx.ninja 会报
# unknown pool name 'highmem_pool'）和 -w dupbuild=warn（这棵树里有几个
# 和 bcc 无关的 vendor/etc 打包文件被重复定义，降级成警告忽略即可）。
# ---------------------------------------------------------------------------
log "开始编译 ${#TARGET_PATHS[@]} 个目标 (jobs=$JOBS) ..."
for p in "${TARGET_PATHS[@]}"; do
	vlog "  目标: $p"
done

# soong 生成的 ABI 规则里用 shell 变量 $OUT_DIR（完整 make 流程会 export，
# SOONG_ONLY 流程没人设），不设会让 header-abi-dumper 收到空 root dir 而失败。
export OUT_DIR="${OUT_DIR:-out}"

BUILD_LOG="$(mktemp)"
# shellcheck disable=SC2086
if ! "$NINJA" -f "$COMBINED_NINJA" -w dupbuild=warn -j "$JOBS" "${TARGET_PATHS[@]}" \
		> "$BUILD_LOG" 2>&1; then
	log "ninja 编译失败，完整输出："
	cat "$BUILD_LOG" >&2
	rm -f "$BUILD_LOG"
	die "ninja 编译失败"
fi
[ "$VERBOSE" = 1 ] && cat "$BUILD_LOG" >&2
rm -f "$BUILD_LOG"
log "编译完成"

# ---------------------------------------------------------------------------
# 第6步：产物路径回显 + 可选收集到 --out 目录。
# ---------------------------------------------------------------------------
echo "---- 产物路径 ----"
for p in "${TARGET_PATHS[@]}"; do
	[ -f "$p" ] && echo "$TREE/$p"
done

if [ -n "$COLLECT_OUT_DIR" ]; then
	mkdir -p "$COLLECT_OUT_DIR" || die "创建 --out 目录失败: $COLLECT_OUT_DIR"
	copied=0
	for p in "${TARGET_PATHS[@]}"; do
		if [ -f "$p" ]; then
			cp -f "$p" "$COLLECT_OUT_DIR/" && copied=$((copied + 1))
		fi
	done
	log "已收集 $copied 个产物到: $COLLECT_OUT_DIR"
fi

log "全部完成"
