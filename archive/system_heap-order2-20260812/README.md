# system_heap order3/2/1 分配改动归档（2026-08-12）

## 内容

Pixel 私有 dma-buf heap（`private/google-modules/soc/gs/drivers/dma-buf/heaps/samsung/system_heap.c`）的本地改动：
- `orders[]`：`{9, 8, 4, 0}` → `{9, 8, 4, 3, 2, 1, 0}`（允许 order3/order2/order1 分配，原本跳过直接到 order0）
- `order_flags[]`：4 项 → 7 项（order3/2/1 用 HIGH_ORDER_GFP）

来源提交：`78ae295bc`（local: build_slider and system_heap tweaks，2026-07-02，仅 system_heap.c 部分）

## 归档文件

- `system_heap_order2.patch`：该改动的完整 diff（git apply 可应用/反向应用）

## 状态

2026-08-12 已从代码中移除（提交 `d6ac624d8`，反向应用仅此文件，build_slider.sh 改动保留未动）。当前 `orders[]={9,8,4,0}`。

## 恢复方法

```bash
cd ~/learn_os/pixel/private/google-modules/soc/gs
git apply ~/.agents/archive/system_heap-order2-20260812/system_heap_order2.patch
# 提交或按需处理
```

## 背景

baseline 4K 实验期间观察到 `alloc_success_order2` 持续增长，排查发现该本地改动让 Pixel system_heap 在 buffer 分配时允许 order2 分配（gralloc/图形路径）。UFFD（`uffd_mfill_order2`）与 COW（`mthp_cow_order2`）开关均已确认关闭，本改动是 order2 分配的来源之一。
