# D6 测试规格（C12–C15 log_view 看板增强）

- 配套文档：`docs/patches/log_view_dashboard.md`（被验证对象）
- 适用范围：实施阶段在 `/home/nzzhao/.agents/skills/log_view/tests/` 下新增的测试
- 对齐既有模式：
  - 服务端单测：仿 `tests/test_server.py`（`WorkspaceMixin` + `create_server` + `fetch_json` + `wait_for`）
  - UI 测试：仿 `tests/ui/incremental.spec.js` + `tests/ui/helpers.js`
    （`createWorkspace` / `writeFile` / `fetchJson` / `waitFor` / `startRegistry` / `stopRegistry`）

## 通用夹具说明

- `progress.json` 最小样例（写入 round 目录）：

```json
{"round":"baseline","phase":"workload","percent":63,"eta":"12:30:00","active_logs":[".worklog/t/rounds/baseline/logs/driver.log"]}
```

- `log_paths.json` 最小样例（写入 round 目录）：

```json
{"run_dir":".worklog/t/rounds/baseline","logs":{"driver":".worklog/t/rounds/baseline/logs/driver.log","launch":".worklog/t/rounds/baseline/logs/launch.log"}}
```

- 大文件：用 `truncate` 制造稀疏文件（如 51MB），写入即时、内容为 `\0`，满足 size 判定即可。
- 新鲜度注入：`/api/running?fresh=<秒>` 参数 + `os.utime` 改 mtime 控制 fresh/stale 归属。

## 一、服务端单测（新增 `tests/test_server_dashboard.py`）

### C12 `/api/running`

| # | 用例 | 断言 |
|---|---|---|
| T12-1 | workspace 写入 1 个新鲜 progress.json | `fresh` 长度 1，`topic/round` 正确，`progress.percent==63`，白名单外字段被丢弃 |
| T12-2 | 同文件 `os.utime` 改为 1 小时前 | 归入 `stale`，`fresh` 为空 |
| T12-3 | 写入畸形 progress.json（非法 JSON） | 归入 `broken` 且带 error，`fresh/stale` 不受影响 |
| T12-4 | 非 rounds 位置的 progress.json（如 `/tmp` 同级假文件、主题顶层） | 不被收集（只认 `.worklog/<topic>/rounds/<round>/progress.json` 形态） |
| T12-5 | 无任何 progress.json | `{"fresh":[],"stale":[],"broken":[]}` |

### C13 `/api/tail/sources` 与 `/api/tail`

| # | 用例 | 断言 |
|---|---|---|
| T13-1 | 有 log_paths.json 的轮次 | sources 含该轮，logs 的 label/path/size_bytes 正确 |
| T13-2 | 畸形 log_paths.json | 记入 `broken`，不中断整体 |
| T13-3 | `from=0&limit=8` 读小文件 | 返回 `chunk` 为前 8 字节，`offset=8`，`eof=false`（未到尾） |
| T13-4 | `from=文件尾` | `eof=true`，`chunk` 为空 |
| T13-5 | 追加写入后再 `from=<原 size>` | 只返回新增字节（增量语义） |
| T13-6 | `file=../越界路径` 与绝对路径逃逸 | HTTP 403 `{"error":"forbidden"}` |
| T13-7 | 51MB 稀疏文件 | HTTP 413 `{"error":"too_large","size_bytes","max_bytes"}`（server 第二道防线） |
| T13-8 | 不存在文件 | HTTP 404 |
| T13-9 | `limit` 上限钳制：请求 1MB | 返回不超过 256KB（服务端钳制常量） |

### C14 `/api/open`

| # | 用例 | 断言 |
|---|---|---|
| T14-1 | 无编辑器配置（无 editor_config.json） | `{"ok":false,"error":...}` 含"未配置编辑器" |
| T14-2 | 配置 `["/bin/true","{file}"]` + 存在的 workspace 文件 | `ok=true` 且含 `pid`；用 `os.kill(pid,0)` 或进程存活检查确认被调用 |
| T14-3 | 配置 `["/nonexistent-editor","{file}"]` | `ok=false`，error 含"编辑器不可用" |
| T14-4 | `file` 越界 | `ok=false`，error 含 forbidden |
| T14-5 | 配置 `["/bin/sh","-c","rm -rf {file}"]`（注入尝试） | 校验（C15 规则）应**在保存时拒绝**；本用例验证 open 对已存在恶意配置仍以 `shell=False` 参数数组执行、不得出现注入行为（可用 `["/bin/true","a; echo pwned"]` 断言无 shell 解析） |

### C15 `/api/editor-config` GET/POST

| # | 用例 | 断言 |
|---|---|---|
| T15-1 | 无配置文件 GET | 200 默认空配置 `{"editor_command":[]}` |
| T15-2 | POST 合法配置 → GET | 200 `ok=true`；GET 回同一配置；文件落于 `event_layer/editor_config.json` |
| T15-3 | POST 非法 JSON | 400 `{"ok":false,"error":"invalid json"}` |
| T15-4 | POST `editor_command` 非数组 / 空数组 / 无 `{file}` 占位 / `{file}` 出现 2 次 / `["{file}"]` 单命令词 | 各 400，error 带具体原因 |
| T15-5 | POST 成功后连续 GET（幂等） | 两次 GET 结果一致 |
| T15-6 | 写入原子性 | 无 `.tmp` 残留（断言 `editor_config.json.tmp` 不存在） |
| T15-7 | 配置文件被手工改成非法 JSON 后 GET | 500 `{"error":"配置损坏:..."}` |

## 二、UI 测试（新增 `tests/ui/dashboard.spec.js`，Playwright）

### C12 running 视图

| # | 用例 | 断言 |
|---|---|---|
| U12-1 | 建 workspace + 1 个新鲜 progress.json；`page.goto`；`#view-mode` 选 `running` | `[data-testid="running-card"]` 出现；`[data-testid="running-round"]` 含轮次名；进度条 width 含 `63%` |
| U12-2 | 更新 progress.json（percent=80）→ `waitFor` | 卡片进度条变为 80%（2s 轮询生效） |
| U12-3 | 把 mtime 改成 1 小时前 → `waitFor` | 卡片置灰（stale 样式），`data-testid` 仍在但 class 含 stale |
| U12-4 | 点击 `[data-testid="running-log"]` | 日志面板打开且来源下拉已选中该 driver.log |
| U12-5 | 无 progress.json | running 视图显示"没有活跃实验" |

### C13 日志面板

| # | 用例 | 断言 |
|---|---|---|
| U13-1 | 建 log_paths.json + driver.log（若干行）；点 `#log-panel-btn`；`#log-source` 选中 driver | `#log-output` 出现 `.log-line`，含首行文本 |
| U13-2 | 追加写 driver.log 一行 → `waitFor`（1s 轮询） | 新行出现在面板（增量 tail） |
| U13-3 | 两个来源各开一个窗口（标签） | 切换标签各自显示对应内容；关闭一窗口不影响另一窗口 |
| U13-4 | 51MB 稀疏文件选为来源 | 出现 `[data-testid="tail-too-large"]` 且 `.size-big` 样式；点击 `[data-testid="tail-dismiss"]` 后提示消失 |
| U13-5 | 轮询中 server 返回 413（手工触发阈值场景可用注入或小文件配合 mock server 响应） | 同样渲染 `tail-too-large`，窗口停止轮询 |

### C14 路径操作 + server-exec 打开

| # | 用例 | 断言 |
|---|---|---|
| U14-1 | 表内路径行：`data-testid="path-open"` 元素存在；`body.ctrl-active` 类存在时其颜色类生效（可断言 class/visibility 变化） | 钩子存在且 CSS 生效 |
| U14-2 | 配置 `["/bin/true","{file}"]` 后 Ctrl+点击 `[data-path]` | toast 出现成功文案（data-testid="open-ok" 或复用 sync-status 文本断言） |
| U14-3 | 不配置编辑器时点击 | toast 出现错误文案 `[data-testid="open-error"]`，页面未导航（URL 不变） |
| U14-4 | 配置为不存在命令时点击 | 同上错误 toast，文案含"编辑器不可用" |

### C15 设置面板

| # | 用例 | 断言 |
|---|---|---|
| U15-1 | 点 `#settings-btn`；面板可见且输入框预填当前配置（无配置时为空/占位） | 面板 DOM 可见 |
| U15-2 | 输入 `code -r {file}` → 保存 | toast"已保存"；GET `/api/editor-config` 返回 `["code","-r","{file}"]` |
| U15-3 | 输入不含 `{file}`（如 `code -r`）→ 保存 | toast 显示 400 error 文案，配置未被覆盖 |
| U15-4 | 关闭面板再打开 | 显示刚保存的配置（GET 重读） |

## 三、回归与全局检查（实施阶段必跑）

| # | 用例 | 断言 |
|---|---|---|
| R-1 | 既有 `tests/test_server.py`、`tests/ui/incremental.spec.js` 全部用例 | 不回归（新增 API 不得破坏 revision 同步、下载、搜索） |
| R-2 | `/api/running`、`/api/tail` 高频轮询下 `/api/meta` 持续可响应 | 无死锁/饿死（对齐 test_server.py 既有 `test_watcher_publish_survives_continuous_api_meta_polling` 思路） |
| R-3 | 越界访问 4 个新 API（`../`、绝对路径） | 全部 403/404，无文件被读取或执行 |
| R-4 | 大文件 413 后 `/files/` 与下载功能仍正常 | 其它路径不受 TAIL_MAX 影响 |
| R-5 | 前端常量与 server 常量同源 | `TAIL_MAX` 注入值等于 server 模块常量（单测断言渲染 HTML 含 `__TAIL_MAX__` 展开值） |

## 四、执行与结果记录

- 服务端：`cd log_view && python3 -m pytest tests/test_server_dashboard.py -q`（或 unittest 风格，与既有 test_server.py 一致）
- UI：`cd log_view/tests/ui && npx playwright test dashboard.spec.js`
- 结果写入 `tests/results/D6/SMOKE.txt`（pass/fail 计数 + 失败摘要）
