---
name: pixel-android17-pinned-20260731
description: The exact 2026-07-31 initial-sync pin set for the pixel_android17 workspace (63 projects, sha-level). Reconstructed from per-repo git reflogs and frozen as a pinned manifest (revision=<sha> for every project) so repo sync is deterministic and the workspace never drifts again. Contains the TSV, the pinned manifest, and a one-shot restore script.
---

# pixel_android17 pinned 20260731

2026-07-31 首次 `repo sync` 创建的 pixel_android17 工作区，其**完整 63 项目组合**（sha 级）。
原始清单只 pin 分支名（android-mainline / main-kernel / android-gs-raviole-mainline），会随主线漂移；
本归档从每个仓库的 reflog 重建出当时的解析结果，并冻结为 pinned manifest。

Kernel tree:
- `/home/nzzhao/learn_os/pixel_android17`

Key values:
- common = `59b735704e0b2c1cc2cc58a223eec27fd2e4f7f5`（Linux 7.1.0）
- rust-toolchain/linux-x86 = `1c1fb80047f420a26b65c70937d6448e54ea85d9`（1.95.0/1.96.0，无 1.97）
- rust-toolchain/linux-musl-x86 = `7b4a5d298586b091637df6a94809a319341dc4be`
- clang/host/linux-x86 = `a53174e57c2c41fa7185885124350b2a476d7436`
- build/kernel = `65d9d2760576b20624fa9acc9051f23dcfcb23c4`
- 完整 63 行见 `pinned-raviole-20260731.tsv`

Files:
- `pinned-raviole-20260731.tsv`：63 行 `<path>\t<full sha>`
- `pinned-raviole-20260731.xml`：pinned manifest（每项目 revision=sha；由 `repo manifest -r` 生成并与 TSV 零差异）
- `restore_pinned_0731.sh`：一键恢复脚本（逐项目 checkout + 启用 pinned manifest）
- `sha256sums.txt`

Use policy:
- 需要与 2026-07-31 组合一致时（实验对照、复现历史结果）执行 restore。
- 恢复后如需更新，先另存新的 pinned manifest，不要用分支名 manifest 直接 sync。

Quick restore:

```bash
bash /home/nzzhao/.agents/skills/archive/pixel-android17-pinned-20260731/restore_pinned_0731.sh
```

启用效果：`repo sync` 将以 sha 形式同步（确定性）；pixel_android17 已在本会话内启用该 manifest。
