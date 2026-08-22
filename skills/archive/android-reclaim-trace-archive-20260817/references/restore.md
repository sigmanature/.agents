# Restore — 回收 trace/计数点恢复说明

## 前提

- 目标树：`/home/nzzhao/learn_os/pixel/common_my_dec`
- patch 基于当前工作树（未提交改动）生成；若树已前移，用 `git apply --3way` 或按 `snapshots/` 手动对照
- 归档 patch 只含回收 trace 相关改动（3 文件 28 hunk）；**不含** swap.c 的 large-folio static_key 等无关改动

## 恢复命令

```bash
cd /home/nzzhao/learn_os/pixel/common_my_dec
git apply --check /home/nzzhao/.agents/skills/archive/android-reclaim-trace-archive-20260817/patches/0001-reclaim-trace-counters.patch
git apply /home/nzzhao/.agents/skills/archive/android-reclaim-trace-archive-20260817/patches/0001-reclaim-trace-counters.patch
```

## 构建 + 刷机 + 实验

```bash
# 1. 构建（增量）
cd /home/nzzhao/learn_os/pixel && BUILD_SLIDER_LANE=my_dec ./build_slider.sh --lane my_dec
# 2. 刷 GKI kernel（vendor_boot 由 launch 脚本负责）
adb reboot bootloader
fastboot flash boot pixel/out/workspaces/slider_my_dec/out/slider/dist/boot.img
fastboot reboot
# 3. 实验（launch 自动：刷 vendor_boot + zram8G + baseline 参数 + 自检 + 50 轮）
cd /home/nzzhao/.agents/skills/.roo/skills/android-thp-fallback-sampler
FOLIO_S=<serial> OUT_DIR=<new_dir> MANIFEST=<new_dir>/run_manifest.json bash scripts/launch_baseline_4k.sh
```

## 关键陷阱（踩过，务必注意）

1. **manifest 必须注入 trace 配置再启动**：`run_memstress_and_collect_logs.py --from-manifest` 启动时读 `sample_config.trace`，然后**覆盖写 manifest（丢 sample_config）**。
   每次新建实验目录都要重新注入（`inject_trace_cfg` 样式，events 见 inventory），不要 cp 旧目录的 manifest。
2. **zram 必须开**：不开 zram → `get_scan_count SB=FILE reason=no_swap_anon` → anon 完全不扫 → anon_cost=0（数据无效）。
   launch 脚本 `ensure_zram()` 幂等自开 8G（重启后 zram 丢失，launch 会重开）。
3. **trace 解析**：trace_pipe 跨行拼接（一行多事件），必须逐行 `re.findall`，不能用"每行一个事件"假设。
4. **分析**：`scripts/analyze_cost_keep.py <run_dir>` 输出 `cost_keep_analysis.md`；trace_main.txt 需先由 runner 的 stop_trace_probe 拉到 run_dir。

## 开销提示

- trace_printk 事件密度高（cost 事件 ms 级、每批次 3-4 行），main buffer 建议 ≥16MB
- 正常构建（非分析实验）不要应用此 patch

## 撤销

```bash
git checkout -- mm/vmscan.c mm/swap.c include/linux/vmstat.h
# 或 git apply -R <patch>
```
