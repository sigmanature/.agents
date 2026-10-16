# migref restore

## 前置

- 目标树：`/home/nzzhao/learn_os/pixel/common_my_dec`（或同结构内核树）
- 挂钩点结构未变（pagemap.h 的 `folio_attach_private` / `__readahead_folio`）

## 恢复步骤

```bash
ARC=/home/nzzhao/.agents/skills/archive/pixel-common-migref-20260930
cd /home/nzzhao/learn_os/pixel/common_my_dec

cp "$ARC/snapshots/mm-migref.c" mm/migref.c
cp "$ARC/snapshots/include-linux-migref.h" include/linux/migref.h

git apply --check "$ARC/patches/migref-hook-sites.patch" \
  && git apply "$ARC/patches/migref-hook-sites.patch"
```

若 `git apply --check` 失败（文件上下文已变），按补丁中的 4 个 hunk 手工落：
pagemap.h 的 include（1 行）与两处 `migref_touch`（各 1 行）、mm/Makefile 的 `obj-y += migref.o`（1 行）。

## 使能与使用

- 默认 static key 关闭；`echo 1 > /sys/kernel/debug/migref/enabled` 开启 touch 记录
- `cat /sys/kernel/debug/migref/events` 读失败 ring（支持阻塞读）；`watch`/`status` 看 watch 表与统计；`reset` 复位
- 重新编译并重启后生效

## 注意

- 恢复即分配约 128MB ring + 1M 槽 watch 表（开机即占用）
- migrate.c 的 `"migref_fail"` 日志标签在归档时被改名为 `"refmismatch"`；恢复 hook 补丁**不包含**把它改回来（纯文本，不影响功能）
- 该诊断只跟踪 order-0 folio
