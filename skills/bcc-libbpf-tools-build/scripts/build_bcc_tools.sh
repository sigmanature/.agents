#!/usr/bin/env bash
# bcc libbpf-tools 交叉编译脚本（host 直编，不经过 Soong）
#
# 用户最终体验：
#   给一棵 AOSP 代码树和工具名，脚本用 host 的 clang/bpftool/交叉 gcc 直接
#   编出 aarch64 静态二进制，打印路径，可选收集到一个目录方便 adb push。
#   全程不 source envsetup、不 lunch、不改 Android.bp、不生成 soong 规则。
#
# 用法：
#   build_bcc_tools.sh --tree /home/nzzhao/learn_os/android17 --tool pg_lifecycle
#
#   build_bcc_tools.sh --tree /home/nzzhao/learn_os/android17 \
#                       --tool pg_lifecycle --tool tasktime --out /tmp/bcc_bin
#
# 必须的参数：
#   --tree   AOSP 代码树根目录（含 external/bcc/libbpf-tools 和 external/libbpf）
#
# 编译目标（二者之一，必须指定）：
#   --tool NAME   编译单个工具，可重复传多次编多个
#   --all         编译 external/bcc/libbpf-tools 下所有自包含工具
#                 （有 X.bpf.c 且 X.c 存在；依赖额外 static_libs 的工具会失败并提示）
#
# 可选参数：
#   --out DIR         编译产物的收集目录（默认不收集，只打印产物路径）
#   --build-dir DIR   中间产物目录（默认 <tree>/out/bpf_tools_hostbuild）
#   --arch NAME       目标架构，默认 arm64
#   --jobs N          并行编译 job 数，默认 2/3 nproc
#   --strip / --no-strip
#                     是否 strip 产物（默认 strip；--no-strip 保留符号/调试信息）
#   --rebuild-libbpf  强制重新交叉编译 libbpf.a（默认按源码 mtime 自动判断）
#   --vmlinux FILE    用指定 vmlinux.h（建议用目标设备 /sys/kernel/btf/vmlinux 生成）
#                     覆盖树里 libbpf-tools/<arch>/vmlinux.h，跨机型/内核版本时必用
#   --lunch TARGET    兼容旧调用，仅接受并忽略（本脚本不走 Soong）
#   -v/--verbose      打印每一步执行的完整命令
#
# 依赖（host）：
#   - AOSP 树：external/libbpf/src、external/bcc/libbpf-tools
#   - 交叉工具链：aarch64-linux-gnu-gcc / ar / strip（Debian: g++-aarch64-linux-gnu）
#   - 静态库：libelf.a / libz.a / libzstd.a（Debian: libelf-dev:arm64 等）
#   - bpftool（host 版，用于 gen skeleton）
#
# 退出码：0=成功；非0=失败，并给出失败的工具名和原始报错摘录。

set -u -o pipefail

SELF="$(basename "$0")"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
log()  { echo "[$SELF] $*" >&2; }
vlog() { [ "$VERBOSE" = 1 ] && echo "[$SELF][v]" "$*" >&2 || true; }
die()  { echo "[$SELF][ERROR] $*" >&2; exit 1; }

usage() {
	sed -n '2,45p' "$0" | sed 's/^# \{0,1\}//'
}

TREE=""
TOOLS=()
DO_ALL=0
COLLECT_OUT_DIR=""
BUILD_ROOT=""
ARCH="arm64"
_nproc="$(nproc 2>/dev/null || echo 4)"
JOBS=$(( _nproc * 2 / 3 )); [ "$JOBS" -lt 2 ] && JOBS=2
DO_STRIP=1
FORCE_LIBBPF=0
VMLINUX_OVERRIDE=""
VERBOSE=0

while [ $# -gt 0 ]; do
	case "$1" in
	--tree) TREE="$2"; shift 2 ;;
	--tool) TOOLS+=("$2"); shift 2 ;;
	--all) DO_ALL=1; shift ;;
	--out) COLLECT_OUT_DIR="$2"; shift 2 ;;
	--build-dir) BUILD_ROOT="$2"; shift 2 ;;
	--arch) ARCH="$2"; shift 2 ;;
	--jobs) JOBS="$2"; shift 2 ;;
	--strip) DO_STRIP=1; shift ;;
	--no-strip) DO_STRIP=0; shift ;;
	--rebuild-libbpf) FORCE_LIBBPF=1; shift ;;
	--vmlinux) VMLINUX_OVERRIDE="$2"; shift 2 ;;
	--lunch) shift 2 ;;
	-v|--verbose) VERBOSE=1; shift ;;
	-h|--help) usage; exit 0 ;;
	*) die "未知参数: $1 (用 -h 查看用法)" ;;
	esac
done

[ -n "$TREE" ] || die "必须指定 --tree <AOSP代码树根目录>"
[ -d "$TREE" ] || die "--tree 目录不存在: $TREE"
if [ "$DO_ALL" = 0 ] && [ "${#TOOLS[@]}" -eq 0 ]; then
	die "必须指定 --tool NAME（可多次）或 --all"
fi

TOOLS_SRC="$TREE/external/bcc/libbpf-tools"
LIBBPF_SRC="$TREE/external/libbpf/src"
[ -d "$TOOLS_SRC" ] || die "找不到 $TOOLS_SRC"
[ -d "$LIBBPF_SRC" ] || die "找不到 $LIBBPF_SRC"
[ -f "$TOOLS_SRC/$ARCH/vmlinux.h" ] || die "找不到 $TOOLS_SRC/$ARCH/vmlinux.h"

BUILD_ROOT="${BUILD_ROOT:-$TREE/out/bpf_tools_hostbuild}"
INC_DIR="$BUILD_ROOT/inc"
LIBBPF_OUT="$BUILD_ROOT/libbpf-$ARCH"
OUT_DIR_TMP="$BUILD_ROOT/out-$ARCH"
mkdir -p "$INC_DIR/bpf" "$LIBBPF_OUT" "$OUT_DIR_TMP" || die "创建中间目录失败: $BUILD_ROOT"

# ---------------------------------------------------------------------------
# 工具链探测
# ---------------------------------------------------------------------------
case "$ARCH" in
arm64) CROSS_PREFIX="aarch64-linux-gnu"; BPF_ARCH_DEF="__TARGET_ARCH_arm64" ;;
arm)   CROSS_PREFIX="arm-linux-gnueabi"; BPF_ARCH_DEF="__TARGET_ARCH_arm" ;;
x86_64) CROSS_PREFIX="x86_64-linux-gnu"; BPF_ARCH_DEF="__TARGET_ARCH_x86" ;;
*) die "不支持的 --arch: $ARCH" ;;
esac

CROSS_GCC="${CROSS_PREFIX}-gcc"
CROSS_GXX="${CROSS_PREFIX}-g++"
CROSS_AR="${CROSS_PREFIX}-ar"
CROSS_STRIP="${CROSS_PREFIX}-strip"
command -v "$CROSS_GCC" >/dev/null 2>&1 || die "找不到交叉编译器 $CROSS_GCC（apt install gcc-${CROSS_PREFIX#*-})"
command -v "$CROSS_AR" >/dev/null 2>&1 || die "找不到 $CROSS_AR"

# clang：优先用树里最新的 prebuilt，回退到 PATH 里的 clang
CLANG=""
for c in "$TREE"/prebuilts/clang/host/linux-x86/clang-r*/bin/clang; do
	[ -x "$c" ] && CLANG="$c"
done
[ -n "$CLANG" ] || CLANG="$(command -v clang || true)"
[ -n "$CLANG" ] || die "找不到 clang（树里没有 prebuilts/clang，PATH 里也没有）"
vlog "clang: $CLANG"

BPFTOOL="$(command -v bpftool || true)"
[ -n "$BPFTOOL" ] || BPFTOOL="/usr/sbin/bpftool"
[ -x "$BPFTOOL" ] || die "找不到 bpftool（需要它来 gen skeleton）"
vlog "bpftool: $BPFTOOL"

# 静态库探测（取交叉 sysroot 下的版本）
CROSS_LIBDIR="/usr/lib/$CROSS_PREFIX"
find_static_lib() {
	local name="$1" d
	for d in "$CROSS_LIBDIR" "/usr/lib/gcc-cross/$CROSS_PREFIX"/*; do
		[ -f "$d/$name" ] && { echo "$d/$name"; return 0; }
	done
	return 1
}
LIBELF="$(find_static_lib libelf.a || true)"
LIBZ="$(find_static_lib libz.a || true)"
LIBZSTD="$(find_static_lib libzstd.a || true)"
[ -n "$LIBELF" ] || die "找不到 $CROSS_LIBDIR/libelf.a（apt install libelf-dev:${ARCH/arm64/arm64})"
[ -n "$LIBZ" ] || die "找不到 $CROSS_LIBDIR/libz.a（apt install zlib1g-dev:${ARCH/arm64/arm64})"
[ -z "$LIBZSTD" ] && log "警告：没有 libzstd.a，若 libelf 带 zstd 支持会链接失败"
vlog "libelf: $LIBELF"; vlog "libz: $LIBZ"; [ -n "$LIBZSTD" ] && vlog "libzstd: $LIBZSTD"

# 可选：用目标设备自己的 BTF 生成的 vmlinux.h 覆盖树里的旧头
VMLINUX_INC=""
if [ -n "$VMLINUX_OVERRIDE" ]; then
	[ -f "$VMLINUX_OVERRIDE" ] || die "--vmlinux 文件不存在: $VMLINUX_OVERRIDE"
	VMLINUX_INC="$BUILD_ROOT/vmlinux-$ARCH"
	mkdir -p "$VMLINUX_INC"
	ln -sf "$(readlink -f "$VMLINUX_OVERRIDE")" "$VMLINUX_INC/vmlinux.h"
	log "使用自定义 vmlinux.h: $VMLINUX_OVERRIDE"
fi

# 给 <bpf/bpf_helpers.h> 这种 include 造 bpf/ 目录（AOSP 的 libbpf 头是平铺的）
for h in "$LIBBPF_SRC"/*.h; do
	ln -sf "$h" "$INC_DIR/bpf/$(basename "$h")"
done

# ---------------------------------------------------------------------------
# 第 1 步：交叉编译 libbpf.a（aarch64 ELF，不是 Soong 的 LTO bitcode）
# 只依赖宿主上的 libelf/libz，源码 mtime 不变就复用。
# ---------------------------------------------------------------------------
LIBBPF_A="$LIBBPF_OUT/libbpf.a"
LIBBPF_STAMP="$LIBBPF_OUT/.stamp"
need_libbpf=1
if [ "$FORCE_LIBBPF" = 0 ] && [ -f "$LIBBPF_A" ] && [ -f "$LIBBPF_STAMP" ]; then
	newest=$(find "$LIBBPF_SRC" -maxdepth 1 \( -name '*.c' -o -name '*.h' \) -newer "$LIBBPF_STAMP" -print -quit 2>/dev/null)
	[ -z "$newest" ] && need_libbpf=0
fi

if [ "$need_libbpf" = 1 ]; then
	log "交叉编译 libbpf.a（$ARCH，CC=$CROSS_GCC）..."
	LBOBJ="$LIBBPF_OUT/obj"
	rm -rf "$LBOBJ"
	if ! make -C "$LIBBPF_SRC" -j "$JOBS" \
			CC="$CROSS_GCC" AR="$CROSS_AR" \
			BUILD_STATIC_ONLY=1 OBJDIR="$LBOBJ" DESTDIR="$LIBBPF_OUT/destdir" install > "$LIBBPF_OUT/build.log" 2>&1; then
		log "libbpf 编译失败，日志尾部："
		tail -25 "$LIBBPF_OUT/build.log" >&2
		die "交叉编译 libbpf 失败（完整日志 $LIBBPF_OUT/build.log）"
	fi
	cp -f "$LBOBJ/libbpf.a" "$LIBBPF_A" || die "复制 libbpf.a 失败"
	touch "$LIBBPF_STAMP"
	log "libbpf.a 就绪: $LIBBPF_A"
else
	vlog "复用已有 libbpf.a: $LIBBPF_A"
fi

# ---------------------------------------------------------------------------
# 第 2 步：解析 Android.bp，拿到某个工具的额外源文件和额外依赖
# ---------------------------------------------------------------------------
bp_srcs_of() {
	local tool="$1" f="$TOOLS_SRC/Android.bp"
	awk -v name="$tool" '
		$0 ~ "name: *\"" name "\"" { inblk = 1 }
		inblk && /srcs: *\[/ { insrcs = 1 }
		insrcs {
			while (match($0, /"[^"]+\.c"/)) {
				s = substr($0, RSTART + 1, RLENGTH - 2); print s
				$0 = substr($0, RSTART + RLENGTH)
			}
			if ($0 ~ /\]/) { insrcs = 0 }
		}
		inblk && /^[ \t]*\}/ { exit }
	' "$f" 2>/dev/null | sort -u
}

bp_static_libs_of() {
	local tool="$1" f="$TOOLS_SRC/Android.bp"
	awk -v name="$tool" '
		$0 ~ "name: *\"" name "\"" { inblk = 1 }
		inblk && /static_libs: *\[/ { inlibs = 1 }
		inlibs {
			while (match($0, /"[^"]+"/)) {
				s = substr($0, RSTART + 1, RLENGTH - 2); print s
				$0 = substr($0, RSTART + RLENGTH)
			}
			if ($0 ~ /\]/) { inlibs = 0 }
		}
		inblk && /^[ \t]*\}/ { exit }
	' "$f" 2>/dev/null | sort -u
}

# ---------------------------------------------------------------------------
# 第 3 步：逐个工具编译
# ---------------------------------------------------------------------------
if [ "$DO_ALL" = 1 ]; then
	while IFS= read -r f; do
		base="$(basename "$f" .bpf.c)"
		[ -f "$TOOLS_SRC/$base.c" ] && TOOLS+=("$base")
	done < <(find "$TOOLS_SRC" -maxdepth 1 -name '*.bpf.c' | sort)
	# 去重（--tool 和 --all 同时给时）
	mapfile -t TOOLS < <(printf '%s\n' "${TOOLS[@]}" | sort -u)
	[ "${#TOOLS[@]}" -gt 0 ] || die "没有在 $TOOLS_SRC 下发现任何工具"
fi

BUILT=()
FAILED=()

build_one() {
	local tool="$1"
	local src="$TOOLS_SRC/$tool.c"
	local bpf_src="$TOOLS_SRC/$tool.bpf.c"
	local work="$OUT_DIR_TMP/$tool"
	local bpf_o="$work/$tool.bpf.o"
	local skel="$work/$tool.skel.h"
	local bin="$work/$tool"

	[ -f "$src" ] || { log "[$tool] 跳过：找不到 $src"; FAILED+=("$tool:missing-src"); return 1; }
	[ -f "$bpf_src" ] || { log "[$tool] 跳过：找不到 $bpf_src"; FAILED+=("$tool:missing-bpf-src"); return 1; }
	mkdir -p "$work"

	# 3.1 BPF 字节码
	vlog "[$tool] clang -target bpf ..."
	if ! "$CLANG" -target bpf -D"$BPF_ARCH_DEF" -O2 -g \
			${VMLINUX_INC:+-I"$VMLINUX_INC"} \
			-I"$TOOLS_SRC/$ARCH" -I"$TOOLS_SRC" -I"$INC_DIR" \
			-c "$bpf_src" -o "$bpf_o" > "$work/bpf.log" 2>&1; then
		log "[$tool] BPF 编译失败："
		tail -15 "$work/bpf.log" >&2
		FAILED+=("$tool:bpf-compile")
		return 1
	fi

	# 3.2 skeleton
	if ! "$BPFTOOL" gen skeleton "$bpf_o" > "$skel" 2> "$work/skel.log"; then
		log "[$tool] gen skeleton 失败："
		tail -15 "$work/skel.log" >&2
		FAILED+=("$tool:skeleton")
		return 1
	fi

	# 3.3 loader 源文件（Android.bp 里声明的 srcs，排除 bpf.c）
	local -a srcs=()
	local s
	while IFS= read -r s; do
		[ -z "$s" ] && continue
		[ "$s" = "$tool.bpf.c" ] && continue
		[ -f "$TOOLS_SRC/$s" ] && srcs+=("$TOOLS_SRC/$s")
	done < <(bp_srcs_of "$tool")
	[ "${#srcs[@]}" -gt 0 ] || srcs=("$src")
	if ! printf '%s\n' "${srcs[@]}" | grep -qx "$src"; then
		srcs=("$src" "${srcs[@]}")
	fi
	# bcc_binary_defaults 里默认带的公共 helper（几乎所有工具都依赖）
	for h in trace_helpers.c btf_helpers.c syscall_helpers.c errno_helpers.c map_helpers.c; do
		[ -f "$TOOLS_SRC/$h" ] || continue
		printf '%s\n' "${srcs[@]}" | grep -qx "$TOOLS_SRC/$h" || srcs+=("$TOOLS_SRC/$h")
	done
	# elf 符号化：uprobe_helpers.c 自带真实实现；这棵树里另一个 elf_stub.c 是
	# 返回 NULL 的桩，直接剔除。两者都没有时才用脚本自带的实现。
	srcs=("${srcs[@]/$TOOLS_SRC\/elf_stub.c}")
	if ! printf '%s\n' "${srcs[@]}" | grep -qx "$TOOLS_SRC/uprobe_helpers.c"; then
		srcs+=("$SCRIPT_DIR/elf_helpers_impl.c")
	fi

	local -a extra_libs=()
	[ -n "$LIBZSTD" ] && extra_libs+=("$LIBZSTD")

	# 3.4 链接（静态 glibc，设备上无需任何 .so）
	#     少数工具（如 mm_fault）是 C++，用 gcc 编会报 cxxabi.h/__cxa_demangle，
	#     这时自动改用交叉 g++ 重试一次。
	try_link() {
		local cc="$1" out="$2" addlibs="${3:-}"
		"$cc" -O2 -g -static -include limits.h \
			-I"$work" -I"$TOOLS_SRC/$ARCH" -I"$TOOLS_SRC" -I"$TOOLS_SRC/android" \
			-I"$TOOLS_SRC/unwinder" -I"$INC_DIR" \
			"${srcs[@]}" "$LIBBPF_A" "$LIBELF" "$LIBZ" "${extra_libs[@]}" \
			-lpthread -lrt -ldl -lm $addlibs \
			-o "$out" > "$work/link.log" 2>&1
	}

	vlog "[$tool] link: ${srcs[*]}"
	if ! try_link "$CROSS_GCC" "$bin"; then
		if grep -q 'cxxabi\.h' "$work/link.log" && command -v "$CROSS_GXX" >/dev/null 2>&1; then
			vlog "[$tool] 检测到 C++ 头依赖，改用 $CROSS_GXX 重试"
			if ! try_link "$CROSS_GXX" "$bin"; then
				log "[$tool] C++ 链接失败："
				grep -E 'undefined reference|error:' "$work/link.log" | head -8 >&2
				FAILED+=("$tool:link-cxx")
				return 1
			fi
		elif grep -q '__cxa_demangle' "$work/link.log"; then
			vlog "[$tool] 需要 libstdc++，追加 -lstdc++ 重试"
			if ! try_link "$CROSS_GCC" "$bin" "-lstdc++"; then
				log "[$tool] 需要 libstdc++ 仍失败："
				grep -E 'undefined reference|error:' "$work/link.log" | head -8 >&2
				FAILED+=("$tool:link-stdcxx")
				return 1
			fi
		else
			log "[$tool] 链接失败（常见原因：该工具依赖 Android.bp 里的额外 static_libs）："
			grep -E 'undefined reference|error:' "$work/link.log" | head -8 >&2
			FAILED+=("$tool:link")
			return 1
		fi
	fi

	if [ "$DO_STRIP" = 1 ] && command -v "$CROSS_STRIP" >/dev/null 2>&1; then
		"$CROSS_STRIP" --strip-unneeded "$bin" || true
	fi

	BUILT+=("$bin")
	log "[$tool] 完成: $bin ($(du -h "$bin" | cut -f1))"
	return 0
}

log "开始编译 ${#TOOLS[@]} 个工具 (jobs=$JOBS, arch=$ARCH)"
for t in "${TOOLS[@]}"; do
	build_one "$t" || true
done

# ---------------------------------------------------------------------------
# 第 4 步：结果汇总 + 可选收集
# ---------------------------------------------------------------------------
echo "---- 产物路径 ----"
for p in "${BUILT[@]:-}"; do
	[ -n "$p" ] && echo "$p"
done

if [ "${#FAILED[@]}" -gt 0 ]; then
	echo "---- 失败 ----" >&2
	for f in "${FAILED[@]}"; do echo "  $f" >&2; done
fi

if [ -n "$COLLECT_OUT_DIR" ] && [ "${#BUILT[@]}" -gt 0 ]; then
	mkdir -p "$COLLECT_OUT_DIR" || die "创建 --out 目录失败: $COLLECT_OUT_DIR"
	for p in "${BUILT[@]}"; do cp -f "$p" "$COLLECT_OUT_DIR/"; done
	log "已收集 ${#BUILT[@]} 个产物到: $COLLECT_OUT_DIR"
fi

[ "${#BUILT[@]}" -gt 0 ] || die "没有任何产物编译成功"
[ "${#FAILED[@]}" -eq 0 ] || { log "有 ${#FAILED[@]} 个工具失败"; exit 2; }
log "全部完成"
