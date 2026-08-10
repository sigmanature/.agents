# experiment-standard 架构说明

本 skill 是"长测实验全流程标准化 + 工具自维护"系统的载体。它把用户已有的分散规范
（TASK_CHECKPOINT 参数表、ARCHITECT.md、长测脚本规则、log_paths.json、报告 hook）
编译成机器可执行的自检，并为四个断点各绑一个固定触发点。

## 最小用户需求集合

- 用户（也是最大测试者）只改一个地方：某研究主题顶层的 `PARAMS.md` 参数游标表。
- 说"跑长测"，脚本启动前自己做 gate 自检；表↔现实不一致就拒启动并打印违反了哪条规范。
- 每轮参数快照冻结为该轮 `manifest.json`；历史任一轮用它一步复现。
- log_view 树视图一级级下钻：研究主题 → 轮次 →（可选 cells）→ 文件；报告 docx 在主题顶层。
- 改参数表时，hook 把维护甩给 DeepSeek V4 Flash，减轻主 agent 负担。
- 系统出问题时，人和 agent 都能顺着"每模块的眼 → 诊断路标 → 诊断日志 → 测试 case"定位并固化。

## 名词中文解释（首次出现）

- **研究主题（topic）**：一个研究方向的大文件夹，如 order0-distribution。目录 `.worklog/<主题>/`。
- **轮次（round）**：一套完整配置跑一次，如 baseline / aggressive / kfragd-only。目录 `.worklog/<主题>/rounds/<轮次>/`。
- **单元（cell，可选）**：一轮内多个并列配置点（网格/多设备）时才有。`.../rounds/<轮次>/cells/<单元>/`。
- **游标（cursor）= PARAMS.md**：指向"当前正在配/跑"的那次任务，开关状态可变，唯一手改点。
- **快照（snapshot）= manifest.json**：那次历史实验的冻结配置，用于一步复现。
- **溯源（provenance）= provenance.json**：记录本轮由哪个脚本生成、内核 diff/commit 是什么。
- **失败信物（fail receipt）= FAIL.json**：每层失败时写的三元组，靠 child_fail_ref 串成链。
- **眼（tool log）**：本工具每个模块自己的诊断日志，位于 `event_layer/toollog/<模块>.log`。

## 目录硬约定（两层 + 可选单元）

```
.worklog/<主题>/                      主题层
├── <报告标题>.docx                    报告（报告 hook 生成）
├── PARAMS.md                         游标：参数表 + 轮次表（唯一手改点）
├── ARCHITECT.md                      主题架构说明
├── paths.env                         集约路径（消灭散落 latest-*.env）
└── rounds/<轮次>/                     轮次层
    ├── manifest.json                 配置快照（复现契约）
    ├── provenance.json               溯源：脚本 + kernel diff/commit
    ├── log_paths.json                本轮日志清单
    ├── progress.json                 实时进度
    ├── FAIL.json / FAIL_SUMMARY.md    失败信物 + 汇总
    ├── logs/driver.log
    ├── samples/                      单单元时平铺
    └── cells/<单元>/                  仅多并列配置点时
```

## 组件清单（16 个 + 工具自维护 3 部件）

见 docs/MASTER_SOP.md 的 §0 总表。

## 可行性边界与取舍

- 能机械保证：目录结构、日志清单完整、参数表↔现实一致、配置指纹幂等、manifest 可复现、
  报告位置、provenance 忠实记录、失败链取证、每模块留有定位信息。
- 不能保证：参数语义是否符合实验意图、diff 是否是结果差异真因、数据可信度、根因。这些人工。
- **跨机编辑器打开（deeplink / Remote-SSH）：待定，本轮不做。** 原因：浏览器安全模型禁止网页
  启动任意本地程序；跨机方案依赖 URL scheme 且需路径在访问机可达。本轮只做 server-exec 单模式
  （看板与用户同机时用）。列为未来可选，当前不加任何相关字段/配置/代码。

## 当前状态

- 已完成：本规范文档 + MASTER_SOP.md。
- 未完成：全部 16 组件 + 工具自维护 3 部件的代码实现，由 DSV4 子 agent 分域执行。
- 下一步：见 MASTER_SOP.md 的阶段与域划分。
