# migref inventory（order-0 迁移 refcheck 失败归因）

## 是什么

migref = migration refcheck failure ring + extra-reference attribution。
针对 order-0 folio 的迁移引用计数不匹配（refcheck fail）做现场归因：

- 记录每个 pfn 在若干"touch 点"上被引用的次数；
- refcheck 失败时把该 folio 的现场（ref/mapcount/flags/private/ino/…）连同该 pfn 的 touch 历史写入 ring，供用户态读取分析"多出来的引用从哪来"。

## 构成

| 组件 | 说明 | 位置（快照内行号） |
|---|---|---|
| `struct migref_watch_slot` | 每 pfn 一行：fails 计数 + 各 touch 点 hits[3] | mm-migref.c:48 |
| `struct migref_rec` | 失败现场记录（ts/pfn/flags/private/ino/dev/ref/expected/mapcount/delta/order/hits/fails） | mm-migref.c:30 |
| touch 点 | `MIGREF_SITE_PRIVATE`（folio_attach_private）、`MIGREF_SITE_READAHEAD`（__readahead_folio）；`MIGREF_SITE_LRU_BATCH` 仅定义未接线 | include-linux-migref.h:8 |
| `__migref_touch()` | static-key 门控；只看 order-0；hash 表线性探测（8 槽）累计 hits | mm-migref.c:102 |
| `migref_fail()` | 失败时把现场写 kfifo ring + 更新 watch 表；**移除前内核中无调用者**（migrate.c 的 refcheck 现场采样用的是自己的 printk，标签恰为 "migref_fail"） | mm-migref.c:119 |
| debugfs | `/sys/kernel/debug/migref/{enabled,events,watch,reset,status}` | mm-migref.c:367-376 |
| 初始化 | `late_initcall(migref_init)` | mm-migref.c:382 |

## 资源占用（移除原因）

- ring：`vmalloc(128MB)`（快照 mm-migref.c:358，约 160 万条记录）—— 只要链入内核，即使未使能也会在开机时分配
- watch 表：`vzalloc(1M slots)`（快照 mm-migref.c:359；slot 约 24B → 约 24MB）
- touch 开销：`migref_enabled` static-key 默认关闭，关闭时仅一次分支判断

## 挂钩点（4 处 + 2 个文件本体）

- `include/linux/pagemap.h:18`：`#include <linux/migref.h>`
- `include/linux/pagemap.h:601`：`folio_attach_private()` 内 `migref_touch(folio, MIGREF_SITE_PRIVATE)`
- `include/linux/pagemap.h:1466`：`__readahead_folio()` 内 `migref_touch(folio, MIGREF_SITE_READAHEAD)`
- `mm/Makefile:73`：`obj-y += migref.o`
- `mm/migrate.c` 的 refcheck 采样 printk 标签文本为 `"migref_fail pfn=..."`（非函数调用；归档时已改名为 `refmismatch` 避免误报，纯文本不影响功能）

## 决策历史

- 2026-09-30：kiro 会话（`/home/nzzhao/learn_os/pixel/common_my_dec/logs/kiro_conversation_20260930_20b47eb2-c2e.log`）中询问是否删除 migref，用户答"migref那个先不动吧"（暂缓）。
- 2026-10-12：决定归档并从内核移除（"我不要他们在内核影响了"）；未跟踪的两个文件删除，挂钩点回退。
