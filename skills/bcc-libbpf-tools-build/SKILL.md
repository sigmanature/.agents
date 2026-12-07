---
name: bcc-libbpf-tools-build
description: >
  在 AOSP 代码树里把 external/bcc/libbpf-tools 下的 eBPF 工具（pg_lifecycle、
  runqlat、execsnoop、tasktime、biolatency 等）交叉编译成 aarch64 静态二进制，
  直接 adb push 到设备跑。走 host 直编（clang -target bpf + bpftool gen
  skeleton + 交叉 gcc），不经过 Soong：不改 Android.bp、不生成 soong 规则、
  不需要 source envsetup/lunch。当用户要编 bcc/libbpf-tools 工具、提到
  "新增工具要不要改 Android.bp"、"soong 规则生成太慢/写几个 GB ninja"、
  "libbpf.a 是 LTO bitcode 链不上"、或需要一条几秒出产物的编译路径时使用。
---

# bcc-libbpf-tools-build（host 直编版）

## 为什么不再走 Soong

以前的做法是 `SOONG_ONLY=true m mem_use` 让 soong 生成规则，再用 ninja 编指定
目标。在 AOSP 17 这棵树上，**只要 `external/bcc/libbpf-tools/Android.bp` 变了**
（新增一个工具模块就会变），soong 就会重写整套规则：

```text
build.aosp_arm64.phony.ninja    282 MB
build.aosp_arm64.ninja          368 MB
build.aosp_arm64.0..9.ninja     约 6.9 GB
out/soong/ninja.db              约 6.5 GB
soong_build 峰值 RSS            25 GB（这台 30 GB 内存的机器全程 swap 抖动）
耗时                            20~30 分钟
```

而这个构建产物只是一个几 MB 的设备端可执行文件。所以现在改成 **host 直编**：
不碰 Android.bp，Soong 完全不参与，编一个工具几秒钟。

`Android.bp` 只有在"这个工具要跟着系统镜像发布"时才需要改；临时观测工具不需要。

## 用法

```bash
# 单个工具
~/.agents/skills/bcc-libbpf-tools-build/scripts/build_bcc_tools.sh \
  --tree /home/nzzhao/learn_os/android17 --tool pg_lifecycle

# 多个工具 + 收集到一个目录，方便 adb push
~/.agents/skills/bcc-libbpf-tools-build/scripts/build_bcc_tools.sh \
  --tree /home/nzzhao/learn_os/android17 \
  --tool runqlat --tool tasktime --out /tmp/bpf_bin

# 所有自包含工具（依赖额外 static_libs 的会失败并列出原因）
... --tree /home/nzzhao/learn_os/android17 --all

# 强制重编 libbpf.a（改了 external/libbpf 源码时；平时按 mtime 自动判断）
... --rebuild-libbpf
```

可选参数：`--build-dir DIR`（默认 `<tree>/out/bpf_tools_hostbuild`）、
`--arch arm64|arm|x86_64`、`--jobs N`、`--strip/--no-strip`、`-v`。
`--lunch TARGET` 只为兼容旧调用，接受但忽略。

成功时输出：

```text
[build_bcc_tools.sh] [pg_lifecycle] 完成: <...>/out-arm64/pg_lifecycle/pg_lifecycle (2.4M)
---- 产物路径 ----
/home/nzzhao/learn_os/android17/out/bpf_tools_hostbuild/out-arm64/pg_lifecycle/pg_lifecycle
```

退出码：0 全部成功；2 有工具失败（其余成功）；1 前置条件错误。

## 它做了什么

```text
第 1 步  libbpf.a（一次性，之后按源码 mtime 复用）
         make -C external/libbpf/src CC=aarch64-linux-gnu-gcc \
              BUILD_STATIC_ONLY=1 OBJDIR=.../obj DESTDIR=.../destdir install
         产物 <build-dir>/libbpf-arm64/libbpf.a（aarch64 的 ELF 静态库）

第 2 步  解析 external/bcc/libbpf-tools/Android.bp 里该工具的 srcs，
         补上 bcc_binary_defaults 的公共 helper：trace_helpers.c、btf_helpers.c

第 3 步  每个工具：
           clang -target bpf -D__TARGET_ARCH_arm64 -O2 -g \
                 -I libbpf-tools/arm64 -I libbpf-tools -I <inc> -c X.bpf.c
           bpftool gen skeleton X.bpf.o > X.skel.h
           aarch64-linux-gnu-gcc -static -O2 X.c [helpers] libbpf.a libelf.a \
                 -lz -lzstd -lpthread -lrt -ldl -lm -o X
           aarch64-linux-gnu-strip --strip-unneeded X

第 4 步  打印产物路径；给了 --out 就复制过去
```

## 依赖（host）

```text
- AOSP 树：external/libbpf/src、external/bcc/libbpf-tools、prebuilts/clang
- clang：优先用树里最新的 prebuilts/clang/host/linux-x86/clang-r*/bin/clang
- bpftool：PATH 里或 /usr/sbin/bpftool（只用它的 gen skeleton）
- 交叉工具链：aarch64-linux-gnu-gcc / ar / strip
- aarch64 静态库：/usr/lib/aarch64-linux-gnu/libelf.a、libz.a、libzstd.a
  （Debian/Ubuntu multiarch：libelf-dev:arm64、zlib1g-dev:arm64、libzstd-dev:arm64）
```

## 关键坑（都已在脚本里处理）

1. **不要用 `out/soong/.../libbpf.a`**
   Soong 产物是 LLVM bitcode（LTO）且按 bionic 头编的：
   - `aarch64-linux-gnu-gcc` 链接直接报 `file format not recognized`
   - 用树内 clang 做 LTO 链接能过，但设备上启动就
     `*** stack smashing detected ***`（`__errno`、fortify 符号与 glibc TLS 不兼容）
   所以脚本用交叉 gcc 从 `external/libbpf/src` 重新编一份 ELF 版 `libbpf.a`。

2. **`<bpf/bpf_helpers.h>` 找不到**
   AOSP 的 libbpf 头是平铺在 `src/` 下，没有 `bpf/` 目录布局。脚本在
   `<build-dir>/inc/bpf/` 下建软链。

3. **这棵树缺 bcc 的 `elf.c`**
   树里只有 `elf_stub.c`（`open_elf()` 直接返回 NULL，符号化全废）。脚本自带
   `scripts/elf_helpers_impl.c`（真实 libelf 实现），每个工具都链进去，
   同时把 `elf_stub.c` 从源文件列表里剔除。

4. **vmlinux.h 按架构分目录**
   `libbpf-tools/arm64/vmlinux.h`（软链到 `vmlinux_608.h`），编译 `.bpf.c`
   时必须 `-I libbpf-tools/arm64`。

5. **额外依赖的工具编不过**
   像 `mem_use`（unwinder/libunwindstack/libdexfile_support/liblzma）、
   `biosnoop`（依赖特定内核 tracepoint）等，直接链会报 `undefined reference`。
   脚本会打印前几条并计入失败列表，不中断其它工具。这类工具要么补 host 库，
   要么只能走 Soong 进镜像。

6. **产物是静态 glibc 二进制**
   设备上不需要任何 `.so`，但 glibc 的 NSS（`getpwnam`、DNS）不可用；
   bcc 工具只用到文件/系统调用，实测 `runqlat`、`pg_lifecycle` 正常。

## 验证方法

```bash
adb push <build-dir>/out-arm64/runqlat/runqlat /data/local/tmp/
adb shell 'su -c "chmod 755 /data/local/tmp/runqlat; timeout 4 /data/local/tmp/runqlat 1 1"'
```

注意：编译成功 ≠ 设备上能跑。很多工具的失败是内核配置问题，不是编译问题，例如
`execsnoop` 需要 `syscalls/sys_enter_execve` tracepoint（GKI 默认不开），
会报 `failed to determine tracepoint ... perf event ID`。

## 与旧 Soong 流程的关系

旧脚本的 `--gen-rules-only`、`--force-gen-rules`、`--gen-jobs`、systemd scope
保护等都已删除。如果确实需要把工具编进系统镜像，直接按 Soong 的手工流程改
`Android.bp` 并跑 `m`，不要再用这个脚本。

## 移植性：哪些和机型无关，哪些必须跟着设备走

**和机型无关的部分**

```text
- 产物是静态 aarch64 Linux 二进制，只走 syscall/kprobe/tracepoint，
  不链接设备上的任何 .so，也不依赖 bionic
  -> 同一份二进制可以直接跑在 Pixel / 小米 / 三星等 arm64 设备上
- 交叉 gcc、libelf/libz/libzstd 来自 host 发行版，和厂商 manifest、
  AOSP 用的 clang/gcc 版本无关
- 编译只需要：树里的 external/libbpf/src 和 external/bcc/libbpf-tools
  源码 + 一个支持 -target bpf 的 clang（树里的 prebuilt 或系统 clang 都行）
  -> 如果某个厂商树里没有 bcc/libbpf，随便指到另一棵有它们的 AOSP 树即可，
     产物照样给目标设备用
```

**必须跟着设备走的部分**

1. `vmlinux.h`（最重要）

   脚本默认用树里 `libbpf-tools/<arch>/vmlinux.h`，那是某个固定内核版本
   （这棵树是 6.8）导出的。跨机型/跨内核时，源码里引用到的结构体或字段
   可能不存在/改名，导致编译失败或加载时 CO-RE 重定位失败。

   正确做法：用**目标设备自己的 BTF** 生成，并用 `--vmlinux` 指定：

   ```bash
   adb shell su -c 'bpftool btf dump file /sys/kernel/btf/vmlinux format c' \
       > vmlinux_xiaomi.h
   build_bcc_tools.sh --tree /path/to/aosp --tool runqlat --vmlinux vmlinux_xiaomi.h
   ```

   没被源码引用的字段不会参与 CO-RE，所以只有实际用到的类型必须存在。

2. 内核特性

   ```text
   必须有：CONFIG_DEBUG_INFO_BTF（/sys/kernel/btf/vmlinux）、kprobe、tracepoint
   按工具：具体 tracepoint（例如 execsnoop 要 syscalls/sys_enter_execve，GKI 常关）
   需要时：CAP_BPF/root、kptr_restrict=0（符号化）
   ```

3. 架构

   `--arch arm64|arm|x86_64`；32 位设备要装对应交叉 gcc，libbpf 也要按该架构重编。

**厂商源码差异（脚本已兜住一部分）**

```text
- 厂商 bcc 快照常假设 bionic 头会间接引入 limits.h；脚本用 -include limits.h 兜住
- 少数工具（mm_fault 等）用 __cxa_demangle；脚本自动补 -lstdc++
- 极少数工具是 C++（mem_use 的 cxxabi.h）；脚本自动换交叉 g++ 重试
- Android.bp 结构随 bcc 版本变化，脚本按“解析 srcs + 追加已知公共 helper”
  工作；helper 文件名不同的老版本需要小幅调整脚本

- 依赖 Android.bp 额外 static_libs 的工具（mem_use -> libunwindstack/
  libdexfile_support/liblzma，offcputime 的部分配置等）host 直编编不过，
  这类只能走 Soong 进镜像
```

一句话：**方法本身与机型无关，产物只跟“目标设备的 BTF + 内核特性”绑定**；
树只提供 libbpf/bcc 源码，跟厂商用的 clang/gcc 版本没有关系。

## 边界：什么时候必须走 Soong，什么时候可以直编

一个 bcc 工具分两部分，边界只存在于其中一半：

```text
X.bpf.c          内核字节码：永远可以 host 直编。与 libc 无关，
                 唯一约束是 vmlinux.h 要匹配目标内核。
X.c + helpers    用户态 loader：边界在这里，由它的链接闭包决定。
```

**边界 = loader 的链接闭包**：

```text
闭包 ⊆ { POSIX libc, libbpf, libelf, libz, libzstd }
且每一项都能拿到 aarch64 ELF 静态版
  -> host 直编

闭包里出现只以 Android/bionic 形式存在的库
（libunwindstack、libdexfile_support、liblog、libbase、libcutils、
  libprocessgroup、libnativehelper 等）
  -> 必须 Soong
```

**三档分类**：

```text
档 1  纯 POSIX + libbpf，host 直编：
      runqlat、biolatency、biotop、cachestat、cpudist、exitsnoop、
      offwaketime、syscount、mm_fault、tasktime、pg_lifecycle

档 2  依赖 Android 专有静态库，只能 Soong：
      mem_use（libunwindstack + libdexfile_support + liblzma + cxxabi）、
      任何用 android::base / liblog 的工具

档 3  源码或内核配置问题，与构建方式无关：
      bindsnoop（树里 6.8 的 vmlinux.h 没有 inet_sock.bind_address_no_port，
                 换设备 BTF 生成的 vmlinux.h 可解）
      execsnoop（编得过，但设备内核没开 syscalls/sys_enter_execve
                 tracepoint）
```

**30 秒判定法**：

```text
1) 看 Android.bp 里该工具的 static_libs/shared_libs：
   只有 libbpf/libelf/libz/libzstd/libc/libm/libdl/libpthread -> 档 1
   出现别的 Android 库                                        -> 档 2

2) 看源码 include：
   cxxabi.h、unwindstack/*、android-base/*、log/log.h         -> 档 2

3) 直接试：
   undefined reference 全是 libc/libbpf 的 -> 补 helper 后直编
   出现 _Unwind_*、android::*、unwindstack::*              -> 档 2
```

**为什么 glibc 与 bionic 的差异不构成根本障碍**：静态产物只通过 syscall 与
内核交互，设备上的 bionic 不参与；差异只在链接期（`__errno`、
`__strlen_chk`、`__cxa_demangle`、limits.h 传递性），可以用 shim /
`-include` / 补 `-lstdc++` 绕过。反过来，libunwindstack 这类库是按 bionic +
Android linker 编的，要在 host 编就得把 libbase -> liblog -> libcutils 整条
链一起移植，工作量接近 porting。

所以判断标准是**“这条依赖链能不能用交叉 gcc 从源码重编出 glibc 版本”**，
不是“是不是 Android 代码”。

**还有一条非技术边界**：

```text
adb push 到 /data/local/tmp + su 跑
  -> host 直编够用

要进 /system/bin、开机自启、特定 SELinux domain、随 OTA 发版
  -> 必须 Soong（模块声明/签名/avc/init.rc）
```

一句话总结：只要 loader 能靠“libc + libbpf + libelf”编出来，就和机型无关；
一旦依赖 Android 平台库，就只剩 Soong 一条路。
