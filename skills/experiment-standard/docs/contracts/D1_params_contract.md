# D1 参数契约（D1_params_contract.md）

版本：1（2026-08-09）｜ 负责域：D1（params_lib + check_layout）｜ 使用者：D2 / D3 / D4

**用途**：D2（experiment_lib.sh）、D3（newexp.sh/provenance.py）、D4（describe_round.py 等）
依赖本文件中的函数签名与数据格式做 stub/mock 编码。签名变更必须经架构师评审；
各域只能按本文件声明的签名与字段使用，不得依赖实现细节。

---

## 1. 名词（中文解释）

| 名词 | 含义 | 用户价值 |
|---|---|---|
| 游标（cursor）= PARAMS.md | 主题顶层的参数表+轮次表，唯一手改点 | 用户只改这一个文件 |
| 快照（snapshot）= manifest.json | 某轮冻结的完整配置 | 历史任一轮一步复现 |
| 指纹（fingerprint） | 配置内容的稳定 sha256 前12位 | 配置没变就不重跑（幂等） |
| 探针（probe） | 参数表中"自检"那一行（参数/域/自检/责任脚本） | gate 启动前逐项核对表↔现实 |
| runner | 可注入的可调用对象：probe -> actual | 真实环境是 adb 读取；单测用 mock |

## 2. PARAMS.md 格式（两张表）

### 2.1 参数表（六列，列序固定）

```
| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| RESUME | true | CVD 启动 | launch.log 中无 overlay wipe 行 | cvd_launch_with_adb_proxy.sh | ok |
| uffd_mfill_order2 | 1 | 内核命令行 | /proc/cmdline 的 grep | CVD 启动包装脚本 | ok |
| MEMORY_MB | 8192 | CVD 启动 | 客体系统 MemTotal 约为 8.1 GB | cvd_launch_with_adb_proxy.sh | missing_log |
| zram 大小 | 8G | 客体系统 sysfs | cat /sys/block/zram0/disksize | prepare_cell_device.sh | missing_log |
```

- 列含义：参数名 | 期望值 | 参数所在位置 | 运行时如何验证 | 负责设置并记录该参数的脚本 | 自检状态。
- 值一律**按字符串**读取（"true"、"8192"、"8G"），不做类型转换，保证与 adb 返回的字符串可比。
- 探针即参数表的每一行：`{"param": 参数, "domain": 域, "check": 自检, "owner": 责任脚本}`。
- "状态"列只读取不返回（不参与探针结构）。

### 2.2 轮次表（三列，列序固定）

```
| 轮次 | 说明 | override |
|---|---|---|
| baseline | 默认配置 | {} |
| aggressive | 激进参数 | {"RESUME": false, "MEMORY_MB": "4096"} |
```

- override 规范为**行内 JSON 对象**；回退支持逗号分隔 `key=value`（如 `RESUME=false, MEMORY_MB=4096`）。
- override 值归一为字符串：`true->"true"`、`false->"false"`、`null->""`、数字 `->str`。
- 轮次表可有可无；缺失时 rounds=[]（expand 产出空列表）。

### 2.3 解析规则

- 表头行精确匹配列名才识别为表；分隔行（`|---|---|`）跳过；其他行忽略。
- 空行结束当前表。
- 任何数据行列数不符、参数名为空、轮次名为空、override 无法解析 → 抛
  `ParamsParseError`（带 `path` 与 `lineno`），并先写 toollog（ERROR，含"哪个文件哪一段"）。

## 3. params_lib 函数契约

| 函数 | 签名 | 返回 | 异常 |
|---|---|---|---|
| parse | `parse(params_md_path: str) -> dict` | `{"defaults": {k:v}, "rounds": [{"name": str, "overrides": {k:v}}], "probes": [{"param","domain","check","owner"}]}` | `ParamsParseError`（含文件路径+行号） |
| expand_rounds | `expand_rounds(parsed: dict) -> list[dict]` | `[{"round_name": str, "full_config": {k:v}}]`，override 优先于 defaults | — |
| config_fingerprint | `config_fingerprint(full_config: dict) -> str` | 稳定 sha256 前 12 位（key 排序后序列化） | — |
| to_manifest | `to_manifest(round_name: str, full_config: dict, out_dir: str) -> str` | 写 `<out_dir>/manifest.json`，返回文件路径 | — |
| from_manifest | `from_manifest(manifest_path: str) -> dict` | 读回该轮 full_config（即 manifest 的 `config` 字段） | 文件不存在/JSON 损坏/无 `config` 键时抛异常；指纹不一致只写 WARN 不阻断 |
| verify_runtime | `verify_runtime(full_config: dict, probes: list, runner) -> list[tuple]` | `[(param, expected, actual, ok)]`，ok = `expected == actual` | runner 抛异常不向上传播（记 ERROR，actual=`RUNNER_ERROR: <异常>`，ok=False） |

### 3.1 示例 JSON

parse 返回：

```json
{
  "defaults": {"RESUME": "true", "uffd_mfill_order2": "1", "MEMORY_MB": "8192", "zram 大小": "8G"},
  "rounds": [
    {"name": "baseline", "overrides": {}},
    {"name": "aggressive", "overrides": {"RESUME": "false", "MEMORY_MB": "4096"}}
  ],
  "probes": [
    {"param": "RESUME", "domain": "CVD 启动", "check": "launch.log 中无 overlay wipe 行", "owner": "cvd_launch_with_adb_proxy.sh"},
    {"param": "uffd_mfill_order2", "domain": "内核命令行", "check": "/proc/cmdline 的 grep", "owner": "CVD 启动包装脚本"},
    {"param": "MEMORY_MB", "domain": "CVD 启动", "check": "客体系统 MemTotal 约为 8.1 GB", "owner": "cvd_launch_with_adb_proxy.sh"},
    {"param": "zram 大小", "domain": "客体系统 sysfs", "check": "cat /sys/block/zram0/disksize", "owner": "prepare_cell_device.sh"}
  ]
}
```

expand_rounds 输出（aggressive 轮）：

```json
{"round_name": "aggressive", "full_config": {"RESUME": "false", "uffd_mfill_order2": "1", "MEMORY_MB": "4096", "zram 大小": "8G"}}
```

verify_runtime 输出：

```json
[["RESUME", "false", "true", false], ["uffd_mfill_order2", "1", "1", true], ["MEMORY_MB", "4096", "4096", true], ["zram 大小", "8G", null, false]]
```

## 4. manifest.json 字段（to_manifest 写入，JSON）

| 字段 | 类型 | 含义 |
|---|---|---|
| schema_version | int | 快照格式版本，当前恒为 1 |
| round_name | str | 轮次名 |
| config | object | 该轮完整配置（full_config，值全为字符串） |
| fingerprint | str | `config_fingerprint(config)`（sha256 前12位） |
| created_at | str | UTC ISO8601 时间戳（秒级） |

示例：

```json
{
  "config": {"MEMORY_MB": "4096", "RESUME": "false", "uffd_mfill_order2": "1", "zram 大小": "8G"},
  "created_at": "2026-08-09T14:30:00+00:00",
  "fingerprint": "a1b2c3d4e5f6",
  "round_name": "aggressive",
  "schema_version": 1
}
```

## 5. runner 契约（verify_runtime 注入）

- 可调用：`runner(probe: dict) -> actual`；probe 含 `param/domain/check/owner`。
- 真实环境：用 `probe["check"]`（或 `probe["param"]`）去 adb/系统读取，返回**字符串**。
- 单测：任意 mock 可调用。
- expected 取自 `full_config[probe["param"]]`；配置缺失该参数时 expected=None 且 ok=False（属于配置错误，会暴露）。
- runner 抛异常：捕获后记 toollog ERROR，actual=`RUNNER_ERROR: <异常>`，ok=False。

## 6. check_layout 契约

`check_topic(topic_dir: str) -> list[str]`：返回违规字符串列表，空列表 = 合规。
规则与触发条件：

| # | 规则 | 违规条件 |
|---|---|---|
| 1 | 主题顶层须有 PARAMS.md | 顶层无 PARAMS.md 文件 |
| 2 | 轮次须在 rounds/ 下 | 顶层存在 rounds 之外的目录 |
| 3 | 报告 .docx 须在主题顶层 | rounds/ 等子目录内出现任何 .docx |
| 4 | .worklog 根不得散落 latest-* / *.env / *.printed | 主题目录的父目录（.worklog 根）下存在匹配文件 |
| 5 | 每轮须有 manifest.json | rounds/<轮次>/ 下无 manifest.json |

CLI：`python3 check_layout.py <topic_dir> [--toollog <path>]`
- 合规 → 退出码 0；不合规 → 打印每条违规并退出码 1；用法错误 → 退出码 2。
- 主题目录不存在 → 视为不合规（返回对应违规项，退出码 1）。

## 7. toollog 约定（眼 T1）

- 默认路径：`event_layer/toollog/params_lib.log` 与 `event_layer/toollog/check_layout.log`（相对 workspace）。
- 解析顺序：`set_toollog_path(path)`（模块级）> 环境变量 `EXPERIMENT_TOOLLOG` > 默认相对路径。
- CLI 另接受 `--toollog <path>` 参数（check_layout）。
- 行格式：`<UTC时间> [LEVEL] <消息>`；失败消息必带"哪个文件哪一段"（文件路径+行号/段落）。

## 8. 变更与测试

- 单测：`tests/test_params_lib.py`、`tests/test_check_layout.py`；产物在 `tests/results/D1/`。
- 运行：`cd tests && python3 -m unittest test_params_lib test_check_layout -v`
- 冒烟结果：`tests/results/D1/SMOKE.txt`。
