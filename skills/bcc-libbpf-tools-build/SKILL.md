---
name: bcc-libbpf-tools-build
description: >
  AOSP 代码树里编译 external/bcc/libbpf-tools 下的 eBPF 工具（biolatency、
  mem_use、mm_fault、tasktime 等）。这棵树不能直接 mmm/m（kati 解析全树
  Android.mk 会在无内核预编译目录时报错退出），也不能单独 clone 出去编
  （依赖整棵 AOSP 的 soong/libbpf/elfutils）。用脚本化的 SOONG_ONLY + 手动
  ninja 流程绕过这两个坑。当用户要编译 bcc/libbpf-tools 下的工具、提到
  "SOONG_ONLY"、"out/combined-xxx.ninja"、"multiple rules generate"、
  或者在这棵特定代码树上编译 eBPF 工具报错时使用。
---

# bcc-libbpf-tools-build

## 用户最终体验

用户只需要告诉脚本三件事：**代码树在哪、lunch 哪个 target、要编哪个/哪些工具**，
脚本自动完成剩下的全部步骤，并且把"预期中会出现但其实是正常现象"的报错自动
识别、吞掉，不会让用户误以为失败了。用户最终看到的是：

- 成功：产物的完整路径列表（可选：自动收集到一个目录，方便直接 `adb push`）。
- 失败：脚本会明确指出是哪一步失败（source envsetup / lunch / 生成规则 /
  ninja 编译），并打印该步骤的原始报错内容，不会吞掉真实错误。

```bash
# 编译单个工具
~/.agents/skills/bcc-libbpf-tools-build/scripts/build_bcc_tools.sh \
  --tree /home/docker/p3/vendor \
  --lunch miodm_pudding-feature_cn-userdebug \
  --tool mem_use

# 编译多个指定工具
... --tool mem_use --tool mm_fault --tool tasktime

# 一次编译 libbpf-tools 下全部工具，并收集到 /tmp/bcc_bin
... --all --out /tmp/bcc_bin
```

首次在一棵新代码树上用、或者改过 `external/bcc/libbpf-tools/Android.bp`
之后，脚本会自动重新执行"让 soong 生成 ninja 规则"这一步（耗时 4-5 分钟）；
只改了 `.c`/`.h`/`.bpf.c` 不改 `Android.bp` 时，脚本会跳过这一步直接编译，
不用用户记"什么时候需要重新生成规则"。

## 为什么不能直接 mmm/m external/bcc/libbpf-tools

两条路都堵着，是这棵树自身的状态问题，不是 bcc 代码的问题：

1. **`mmm`/`m`**：会让 kati 解析全树所有 `Android.mk`。这棵树没有内核
   预编译目录（没有 `device/qcom/*-kernel`，也没有
   `out/target/product/<product>/prebuilt_kernel`），解析到某些厂商
   `Android.mk`（如 `vendor/nxp/opensource/driver/Android.mk`）时会直接
   报 `error: Old full prebulit kernel platform is deprecated` 并退出。
2. **`SOONG_ONLY=true m`**：跳过了 kati，但 soong 生成的规则里有几个
   `vendor/etc` 下的打包文件被重复定义（和 bcc 无关），ninja 默认把
   "重复规则"当致命错误直接退出。

脚本采用的方案：借 soong 的手生成规则（它自己那步 ninja 必然失败，忽略），
然后自己手动调用树内 `ninja` 并加 `-w dupbuild=warn` 把重复规则降级成警告。

## 前置依赖（脚本不会自动处理，需要人工一次性完成）

1. **elfutils libelf 的 visibility 补丁**（仅当工具在
   `libbpf-tools/elf/` 子目录下，如 `parse_symbol`、`parse_dbg_fun`，
   或新增工具依赖 `elf/` 下的代码时才需要）：
   `external/elfutils` 的 `libelf` 模块 visibility 列表默认只开放给
   `//external/bcc/libbpf-tools`，不递归覆盖子目录 `libbpf-tools/elf`，
   否则会报：
   ```
   error: external/bcc/libbpf-tools/elf/Android.bp:27:1: module "parse_symbol"
          depends on //external/elfutils:libelf which is not visible to this module
   ```
   改法：在 `external/elfutils/Android.bp` 的 `libelf` visibility 列表里加一行
   `"//external/bcc/libbpf-tools/elf",`。对应 patch：
   https://gerrit.pt.mioffice.cn/c/platform/external/elfutils/+/9742008
2. **代码分支**：`external/bcc` 要切到正确分支（小米环境是
   `git@git.n.xiaomi.com:lipengfei28/bcc.git` 的 `vela-dev` 分支，不要用
   `main`）。用 `scripts/fetch_bcc_repo.sh` 处理，见下文。
3. **root 设备上使用生成的工具前**：
   `echo 0 > /proc/sys/kernel/kptr_restrict`，否则内核回栈无法符号化。

## 脚本说明

### `scripts/fetch_bcc_repo.sh` —— 下载/切换 bcc 源码到指定分支

处理两种情况，自动判断走哪条路，不用用户记两套命令：
- **已有整棵代码树**（`external/bcc` 已是 repo 检出）：加一个 git remote，
  `fetch` + `checkout -B` 切到目标分支，不删除任何东西。
- **全新拿代码**：如果 `external/bcc` 已存在但不是目标仓库，先整个目录
  `mv` 成 `external/bcc.orig`（不删除），再 `clone` 到正确位置。

这是会改变仓库分支指向的操作，脚本默认会先打印将要执行的命令并等待用户
确认（`y/N`），加 `--yes` 跳过确认。

```bash
~/.agents/skills/bcc-libbpf-tools-build/scripts/fetch_bcc_repo.sh \
  --tree /home/docker/p3/vendor \
  --remote git@git.n.xiaomi.com:lipengfei28/bcc.git \
  --branch vela-dev
```

### `scripts/build_bcc_tools.sh` —— 编译

见上文"用户最终体验"的用法示例。内部按顺序做六件事，每件事都有独立的
成功判定（不是单纯看 exit code，因为这条流程里有"正常的失败"）：

1. `cd $TREE && source build/envsetup.sh`，检查 `$ANDROID_BUILD_TOP`
   确实等于 `$TREE`（防止目录传错，比如传了 `/home/docker/p3` 而不是
   `/home/docker/p3/vendor`）。
2. `lunch $LUNCH_TARGET`，检查 `$TARGET_PRODUCT` 非空。
3. 铺 BOLT 占位配置 `out/toolchain/pgo-profiles/bolt/bolt_profiles.json`
   （已存在则跳过）。这个文件平时由 make 流程铺出来，`SOONG_ONLY` 模式
   下没人铺，不铺的话所有开了 `bolt: true` 的模块在分析阶段会报
   `BOLT: failed to read config` 直接退出。
4. 必要时跑 `SOONG_ONLY=true m mem_use` 生成 ninja 规则。这一步**一定**
   会以 `ninja failed with: exit status 1` / `multiple rules generate`
   收尾，脚本认为这是成功标志；只有在此之前出现 `error:` 开头的行才算
   真正失败。幂等判断：对比 `out/soong/build.$TARGET_PRODUCT*.ninja` 和
   `libbpf-tools/Android.bp` 的修改时间，Android.bp 没变就跳过这一步
   （省掉 4-5 分钟）；`--force-gen-rules` 强制重新生成。
5. 从已生成的 ninja 规则文件里 grep 出目标工具的具体输出路径（ninja 不
   认模块名，只认路径），用树内 `prebuilts/build-tools/linux-x86/bin/ninja`
   + `-f out/combined-$TARGET_PRODUCT.ninja -w dupbuild=warn` 编译。
6. 打印产物路径；`--out DIR` 时额外拷贝一份到指定目录。

退出码：0 成功，非0 失败。失败时 stderr 会标注具体哪一步失败并附上该步骤
的原始报错（不会被静默吞掉）。

## 产物位置

```
out/soong/.intermediates/external/bcc/libbpf-tools/<工具名>/android_<arch>_<variant>/<工具名>
```
`parse_symbol`、`parse_dbg_fun` 多一层 `elf/`：
```
out/soong/.intermediates/external/bcc/libbpf-tools/elf/parse_symbol/android_<arch>_<variant>/parse_symbol
```
上面是 strip 过的，推设备用这个；同目录下 `unstripped/` 子目录里是带符号
版本，`addr2line`/调试用这个。注意 `out/target/product/<product>/` 下没有
副本——这是直接编模块产物，没跑安装步骤。

## 常见报错 → 对应脚本检查点

| 报错 | 原因 | 脚本里的检查点 |
|---|---|---|
| `$ANDROID_BUILD_TOP` 为空 | envsetup 没在当前 shell 生效，或传的 `--tree` 不对 | 第1步 |
| `BOLT: failed to read config` | 没铺 BOLT 占位配置 | 第3步（脚本会自动铺，不应再出现） |
| `depends on //external/elfutils:libelf which is not visible` | elfutils visibility 补丁没打 | 见上文"前置依赖" 1 |
| `ninja: ... unknown pool name 'highmem_pool'` | 直接指了 `build.xxx.ninja` 而不是 `combined-xxx.ninja` | 第5步固定用 combined 文件 |
| 编译规则里找不到某工具路径 | 工具名拼错，或 `Android.bp` 里还没加这个模块，或规则是旧的 | 用 `--force-gen-rules` 重新生成一次规则 |
| `ninja: error: out/soong/build.<product>.ninja: ... unexpected EOF` | 上次 `soong_build` 被杀，规则文件只写了一半；mtime 却是新的 | 脚本用 `out/soong/.bcc_libbpf_rules.ok` stamp 判断，不再只看 mtime |
| `internal error: panic in GenerateBuildActions ... restoreModuleBuildActions` | 增量分析在新增模块上 panic | 运行时加 `SOONG_INCREMENTAL_ANALYSIS=false` |
| `header-abi-dumper: Duplicate root dir: <tree>` | soong 的 ABI 规则用 shell 变量 `$OUT_DIR`，SOONG_ONLY 流程没人 export | 第5步已 `export OUT_DIR="${OUT_DIR:-out}"` |
| `vmlinux.h: ... declaration does not declare anything [-Wmissing-declarations]` | BTF dump 里匿名 union 内的畸形前向声明 + `-Werror` | 在 `arm64/vmlinux.h` 顶部加 `#pragma clang diagnostic ignored "-Wmissing-declarations"` |
| `initializing 'unsigned long' with ... 'memdesc_flags_t'` | 新内核把 `folio->flags` 包成了结构体 | 读 `BPF_CORE_READ(folio, flags.f)` |
