# log_view 看板增强补丁规格（C12–C15，域 D6）

- 状态：**补丁规格（只产文档）**，待架构师审后由后续实施（阶段 2）落地
- 适用范围：只改 `/home/nzzhao/.agents/skills/log_view/` 下的
  `registry_dashboard.py`、`registry_server.py`（+ 新增 `tests/ui/*.spec.js` 与 `tests/test_*.py`）
- 实施后必须通过 `docs/patches/D6_test_spec.md` 的用例规格
- 本规格所有行号以提交本规格时的文件为准；实施前请先核对

## 术语（首次出现即解释）

- **看板（dashboard）**：`registry_dashboard.py` 生成的单页 HTML/JS，用户浏览实验文件的面板。
- **进度卡片（progress card）**：running 视图里每个活跃轮次一张卡片，显示进度条/当前阶段/预计完成时间等。
- **日志来源（log source）**：某轮 `log_paths.json` 里声明的某条日志（driver.log、launch.log……）。
- **增量 tail（incremental tail）**：每次只取文件新增字节的"追加读取"，与 `tail -F` 语义一致。
- **路径操作对象（path action object）**：前端把每个文件路径封装成可执行多种操作的对象（预览/下载/打开）。
- **server-exec 打开**：由 server（看板所运行的机器）调用编辑器命令打开文件，而非浏览器本地打开。

## 安全与边界声明（实施与验收必须遵守）

1. **只动 workspace 内的文件**：所有新 API（`/api/running`、`/api/tail`、`/api/open`、`/api/editor-config`）
   一律复用 `registry_server.py` 的 `_safe_workspace_path`（L162–168）做路径白名单校验，越界返回 403。
2. **`/api/open` 是 server 侧执行入口**：本质是"网页 → 宿主机执行命令"。只支持
   server-exec 单模式（看板与用户同机）。编辑器命令必须来自用户自己的
   `event_layer/editor_config.json`，以参数数组形式存储，用 `subprocess.Popen(..., shell=False)`
   调用，禁止字符串拼接进 shell。
3. **跨机 deeplink / Remote-SSH：待定。** 本域不设计不实现，不增加任何相关字段/配置/代码。

---

## C12 实时进度独立视图（新增 running 视图 + `/api/running`）

### 用户最终体验

在视图下拉框选"实时进度"，看到所有"正在跑"的实验轮次卡片：进度条、当前阶段、
预计剩余时间、活跃日志入口；每 2 秒自动刷新，跑完的轮次不再出现。

### 后端：`registry_server.py`

**改哪个函数**：`do_GET`（L99–152），在 `/api/entries` 分支（L137–139）之后插入新分支：

```
if route == "/api/running":
    self._json(self._collect_running(fresh_seconds=self._int(query, "fresh", 300)))
    return
```

**新增私有函数** `_collect_running(self, fresh_seconds: int) -> dict`：

- 在 `self.workspace` 下递归查找 `**/progress.json`（仅限 `.worklog/<topic>/rounds/<round>/progress.json`
  形态；其它位置出现的 progress.json 忽略，避免误读）。
- **新鲜度判定**：`mtime + fresh_seconds >= now` 为 fresh（新鲜），否则归入 stale（过期）。
  默认 `fresh=300`（5 分钟），查询参数 `?fresh=` 可调，供测试注入。
- 每个文件读取后做**白名单字段提取**（只取下列字段，其余丢弃）：
  `round`、`phase`、`percent`、`eta`、`updated_at`、`active_logs`（数组）。
  文件解析失败（JSON 畸形）时跳过该文件并记入 `broken` 数组（path + 原因），不中断整体。
- 响应结构（`_json` 输出）：

```json
{
  "fresh":  [{"topic":"order0-distribution","round":"baseline","path":".worklog/order0-distribution/rounds/baseline/progress.json","updated_at":"...","progress":{"round":"baseline","phase":"workload","percent":63,"eta":"12:30:00","active_logs":[".worklog/order0-distribution/rounds/baseline/logs/driver.log"]}}],
  "stale":  [ ...同结构... ],
  "broken": [{"path":"...","error":"json decode failed"}]
}
```

- **字段契约**：`progress.json` 由 D2 的 `exp_progress` 写入；本域按上述白名单**容错读取**
  （缺字段不报错，卡片显示"未知"）。若 D2 最终字段名不同，实施时只需同步白名单，不改结构。

### 前端：`registry_dashboard.py`

**改哪个函数**：

1. `DASHBOARD_TEMPLATE`（L27–107）内，视图下拉（L53）追加选项：
   `<option value="running">📈 实时进度</option>`。
2. `state`（L65）追加 `runningData:{fresh:[],stale:[],broken:[],lastTs:0}`。
3. 新增 `runningHTML()`：渲染进度卡片区。
4. `render()`（L98）在 `viewMode==='experiment'` 分支之后加：
   `if(state.viewMode==='running'){tbody.innerHTML=runningHTML(state.runningData);nav.textContent=...;return}`
5. 新增 `pollRunning()`：`fetch('/api/running')` → 更新 `state.runningData` → 重渲染
   （仅当视图处于 running 时）。`boot()`（L104）里 `setInterval(pollRunning,2000)`。
   与既有 `poll()`（L88）并存；running 视图依赖前者，其它视图依赖后者。

**进度卡片规格**（runningHTML 渲染的 DOM 契约，UI 测试依赖这些钩子）：

- 卡片容器：`<div class="running-card" data-round="<round名>" data-testid="running-card">`
- 进度条：`<div class="running-bar"><div style="width:<percent>%"></div></div>`
- 文本区：轮次名 `data-testid="running-round"`；阶段 `data-testid="running-phase"`；
  ETA `data-testid="running-eta"`；更新时间 `data-testid="running-updated"`
- 活跃日志入口：`active_logs` 每项一个
  `<button class="running-log" data-path="<相对路径>" data-testid="running-log">`，
  点击后切到 C13 日志面板并把该路径设为默认来源（见 C13）。
- stale/broken 卡片样式置灰（`opacity:.5`），broken 悬停显示错误原因。
- 无 fresh 时显示"没有活跃实验"（复用 `#no-results` 文案习惯）。
- 进度卡样式的 CSS 追加到 L44（`@media` 行之前）的样式块末尾。

---

## C13 多来源日志面板（VSCode OUTPUT 式 + 增量 tail + 大文件拦截）

### 用户最终体验

点击"日志"按钮或 running 卡片上的日志入口，弹出面板：顶部下拉选择"来源"
（一轮的 `log_paths.json` 中声明的日志），面板主体像 VSCode 的 OUTPUT 面板一样持续追加
新行；可开多个窗口（每个来源一个标签页）；文件超过阈值（默认 50MB）时弹"✕ 不加载"，
不拉取内容。

### 后端：`registry_server.py`

**改哪个函数**：`do_GET`，新增两个分支：

```
if route == "/api/tail/sources":
    self._json(self._tail_sources())
    return
if route == "/api/tail":
    self._json(self._tail_file(query.get("file", [""])[0], self._int(query, "from", 0), self._int(query, "limit", 65536)))
    return
```

- `_tail_sources()`：扫描 workspace 下所有 `**/log_paths.json`，返回
  `{"sources":[{"topic","round","log_paths_path","logs":[{"label","path","size_bytes"}]}]}`。
  `log_paths.json` 结构约定（D2 的 `exp_write_log_paths` 写入）：顶层 `{"run_dir", "logs":{<可读名>:<绝对路径>}}`。
  解析失败记 `broken`，不中断。
- `_tail_file(raw_path, from_offset, limit)`：
  1. `_safe_workspace_path(raw_path)` 校验；失败 → `{"error":"forbidden"}`（HTTP 403）。
  2. `stat` 文件；`size > TAIL_MAX_BYTES` 时**直接拒绝**（server 侧第二道防线）：
     返回 `{"error":"too_large","size_bytes":N,"max_bytes":TAIL_MAX_BYTES}`（HTTP 413）。
  3. 打开文件 `seek(from_offset)`，读 `limit` 字节（上限 256KB），返回：
     `{"file","offset":from_offset+len(chunk),"eof":bool,"chunk","size_bytes":total}`。
     文件不存在 → 404。
- **阈值常量**：模块级 `TAIL_MAX_BYTES = 50 * 1024 * 1024`（默认 50MB）。
  前端拦截阈值**必须与此常量同源**（见下）；`rowHTML`（dashboard L93）里 `size-big` 的
  104857600（100MB）是**表格着色**阈值，语义不同，不得混淆——但 C13 的拒绝提示样式
  **复用 `.size-big` 类**（红色警示 `color:#ff7b72`，L41 样式块），实现方式：前端把
  常量注入方式改为由 `render_dashboard` 模板替换（在 `__FILE_TYPES__` 旁加
  `__TAIL_MAX__`，见下），保证前后端同源。

### 前端：`registry_dashboard.py`

**改哪个函数**：

1. `render_dashboard()`（L17–24）追加模板替换：
   `.replace("__TAIL_MAX__", _safe_json(TAIL_MAX_BYTES))`，并在 JS 起始处
   `const TAIL_MAX=__TAIL_MAX__;`。
2. `DASHBOARD_TEMPLATE`：
   - ctrl-bar（L52–56）加按钮 `<button id="log-panel-btn">📜 日志</button>`。
   - 新增面板容器 `<div id="log-panel" hidden>...</div>`：顶栏含来源下拉
     `<select id="log-source">`、窗口标签条 `<div id="log-windows">`、关闭按钮；
     主体 `<div id="log-output">`。
   - 新增 CSS（追加到 L44 之前）：`.log-panel{position:fixed;right:0;bottom:0;width:60vw;max-width:900px;height:45vh;...}`、
     `.log-line{white-space:pre-wrap;word-break:break-all;font-size:.72rem}`、`.size-big` 已存在直接复用。
3. JS 新增：
   - `openLogPanel(initialPath?)`：fetch `/api/tail/sources` 填充下拉；若带
     `initialPath`（来自 C12 卡片）则直接选中对应来源。
   - `tailSource(label, path)`：创建/聚焦一个窗口（标签页，`data-log-label`），
     维护每窗口 `{path, offset:0, eof:false, size_bytes}`。
   - `tailPoll(window)`：`fetch('/api/tail?file=<path>&from=<offset>&limit=65536')`；
     `chunk` 为空且 `eof` 为真 → 停止该窗口轮询；否则把 `chunk` 按行追加为
     `<div class="log-line">`，更新 `offset`。每窗口独立 `setInterval(...,1000)`。
   - **大文件拦截（在发起任何 tail 请求前）**：选中来源时先 `fetch('/api/tail/sources')`
     已带 `size_bytes`，若 `size_bytes > TAIL_MAX`：不创建窗口，弹拦截提示
     （`#log-output` 或 toast 显示
     `<span class="size-big">⚠ 文件 X 超过 50MB，不加载</span>`，数据钩子
     `data-testid="tail-too-large"`）；同时兼容 server 侧 413 响应（`error==="too_large"` 时
     同样渲染该提示并停轮询）。"✕"按钮（`data-testid="tail-dismiss"`）关闭提示。
4. `bind()`（L103）追加：`log-panel-btn` 点击开关面板；`log-source` change 触发选中；
   窗口标签点击切换；关闭按钮移除窗口并清 interval。

**窗口并发上限**：默认最多 8 个窗口，超出时 toast"窗口数已达上限"（可设常量）。

---

## C14 路径操作抽象 + server-exec 打开

### 用户最终体验

路径链接仍是可点操作对象（保留现有能力：csv/tsv 展开、md/json 预览、下载）；新增：
按住 Ctrl 悬停在路径上时高亮（变色），点击 → server 在**本机**用配置的编辑器打开该文件；
未配置编辑器或命令不存在 → 看板顶部弹一条错误消息，页面不动。

### 前端：`registry_dashboard.py`

**改哪个函数**：

1. `pathLink(e, short)`（L92）——把返回的 HTML 从"单链接+下载"升级为**路径操作对象**：
   - 保留：primary 链接（preview/open 逻辑不变）、download 链接（不变）、recent 时间戳。
   - 新增：在同一 `<div class="path">` 内追加
     `<a href="#" data-action="open" data-path="<e.path>" class="path-open" data-testid="path-open" title="Ctrl+点击在 server 本机打开">↗</a>`。
     说明：**Ctrl+悬停变色**由 CSS 实现：`.path:hover .path-open{display:inline-block}` +
     `.path-open{color:#8b949e}`（常态仅 Ctrl 按住时才显示），
     交互绑定：`keydown Ctrl` 时给 `body` 加类 `ctrl-active`，CSS 规则
     `body.ctrl-active .path-open{color:#58a6ff;opacity:1}` 实现"Ctrl+悬停变色→点击"。
   - 实现细节可另选（如整行 hover 变化），但 DOM 钩子 `[data-action="open"][data-path]`
     和 `data-testid="path-open"` 必须保留（UI 测试依赖）。
2. 新增 `openInEditor(entryPath)`：
   `fetch('/api/open?file='+encodeURIComponent(entryPath))` → 按响应渲染结果：
   - `{ok:true}` → toast（`#sync-status` 区域复用，样式沿用 status 文本）"已在 server 打开 <path>"。
   - `{ok:false, error}` → 看板**弹错误消息**：toast 显示 `error` 文本（data-testid="open-error"），
     不导航、不刷新页面。
3. `bind()`（L103）追加 click 委托：`a[data-action="open"]` → `openInEditor(path)`。

### 后端：`registry_server.py`

**改哪个函数**：`do_GET`，新增分支：

```
if route == "/api/open":
    self._json(self._open_in_editor(query.get("file", [""])[0]))
    return
```

**新增** `_open_in_editor(self, raw_path: str) -> dict`：

1. `_safe_workspace_path(raw_path)` 校验；失败 → `{"ok":false,"error":"forbidden"}`。
2. 文件必须存在且是普通文件；否则 `{"ok":false,"error":"not found"}`。
3. 读编辑器配置（复用 C15 的读取函数 `_load_editor_config()`）：
   - 无配置 → `{"ok":false,"error":"未配置编辑器（见设置面板）"}`。
   - `editor_command` 为空数组或 `editor` 字段缺失 → 同上。
4. 命令模板：配置为参数数组，含一个 `{file}` 占位符（校验时强制）；
   展开后 `subprocess.Popen(cmd, shell=False, cwd=self.workspace, stdout/err → /dev/null)`。
   Popen 抛异常（如 `FileNotFoundError`）→ `{"ok":false,"error":"编辑器不可用: <异常>"}`。
5. 成功 → `{"ok":true,"pid":<pid>,"file":raw_path}`。

**安全说明**：`shell=False` + 参数数组 + `{file}` 占位符，杜绝拼接注入；路径经
`_safe_workspace_path` 白名单；命令来源是用户自己的 workspace 配置。这些是**实施硬性要求**。

---

## C15 编辑器配置（server 侧存储 + 设置面板）

### 用户最终体验

看板右上角"⚙ 设置"→ 面板里填写编辑器命令（如 `code -r {file}`），保存即生效；
下次 Ctrl+点击路径时用新命令在 server 本机打开。

### 存储位置与格式（契约）

- 文件：**workspace 侧** `event_layer/editor_config.json`（与 log_registry.sqlite3 同级，
  由 `RegistryStore.event_layer` 约定，server 侧 `_event_path(workspace, ...)` 已有先例，L314–336）。
- 内容：

```json
{
  "editor_command": ["code", "-r", "{file}"],
  "updated_at": "2026-08-09T10:00:00"
}
```

- 校验规则（POST 时强制执行）：
  - 必须是 JSON 对象；`editor_command` 必须是非空字符串数组；
  - 数组元素拼成字符串后必须且只能出现一次 `{file}` 占位符；
  - `{file}` 不能与其它元素同为一个字符串（即 `["{file}"]` 单独成命令词也不允许，
    保证至少有一个程序名）。
- 读取：文件不存在 → 返回默认空配置 `{"editor_command":[]}`（HTTP 200，让看板可直接渲染）；
  解析失败 → `{"error":"配置损坏: <详情>"}`（HTTP 500）。

### 后端：`registry_server.py`

**改哪个函数**：

1. `do_GET` 新增分支：
   `if route == "/api/editor-config": self._json(self._get_editor_config()); return`
2. `do_POST`（L154–160）新增分支（**当前 do_POST 不读 body**，需在 L154 之后先读取）：
   ```
   if route == "/api/editor-config":
       length = int(self.headers.get("Content-Length", 0))
       body = self.rfile.read(length) if length else b""
       self._json(self._set_editor_config(body))
       return
   ```
3. 新增 `_load_editor_config() -> dict`、`_get_editor_config() -> dict`、
   `_set_editor_config(body: bytes) -> dict`：
   - `_set_editor_config`：JSON 解析失败 → 400 `{"ok":false,"error":"invalid json"}`；
     校验失败 → 400（带具体原因）；通过 → 原子写
     （先写 `editor_config.json.tmp` 再 `replace`，模式参考 `_write_state` L354–359），
     成功 → 200 `{"ok":true}`。
   - 写 toollog：`event_layer/toollog/registry_server.log`（追加行：
     时间、动作 GET/POST editor-config、结果）。※ 与 D7 的"眼"约定对齐。
4. `create_server`（L231–247）无需新增属性：编辑器配置每次从文件读取，不做内存缓存，
   避免多进程/多次请求一致性问题。

### 前端：`registry_dashboard.py`

**改哪个函数**：

1. `DASHBOARD_TEMPLATE`：
   - ctrl-bar 或 subtitle 区加 `<button id="settings-btn">⚙ 设置</button>`。
   - 新增设置面板 `<div id="settings-panel" hidden>`：说明文字 + `<input id="editor-cmd">`
     （预填示例 `code -r {file}`）+ 保存按钮 `data-testid="editor-save"` + 关闭按钮。
2. JS 新增：
   - `openSettings()`：fetch `/api/editor-config` → 把 `editor_command` join(' ') 填进输入框。
   - `saveSettings()`：输入串用空白切分得数组（引号内空格不切分——实施时用简单
     split/quote 解析，注明"仅支持空格分隔，含空格路径请用引号"）→ POST
     `/api/editor-config`（`Content-Type: application/json`，body 为 JSON）→
     `{ok:true}` toast"已保存"；`{ok:false,error}` toast 显示 error。
3. `bind()` 追加两个 handler；设置面板关闭时隐藏。

---

## 改动文件/函数总表（架构师审阅清单）

| 组件 | 文件 | 位置（以本规格为准） | 改动 |
|---|---|---|---|
| C12 | registry_server.py | `do_GET` L99–152 + 新增 `_collect_running` | `/api/running` 路由；扫描 progress.json，新鲜度默认 5 分钟 |
| C12 | registry_dashboard.py | L53 下拉、`render` L98、`boot` L104、新增 `runningHTML`/`pollRunning` | running 视图 + 进度卡片 + 2s 轮询 |
| C13 | registry_server.py | `do_GET` + 新增 `_tail_sources`/`_tail_file`；模块级 `TAIL_MAX_BYTES` | `/api/tail/sources`、`/api/tail` 增量接口；>50MB 拒 413 |
| C13 | registry_dashboard.py | `render_dashboard` L17–24（`__TAIL_MAX__`）、`bind` L103、新增面板 DOM/JS | 日志面板 + 多窗口 + 大文件拦截（复用 `.size-big`） |
| C14 | registry_server.py | `do_GET` + 新增 `_open_in_editor` | `/api/open`：`shell=False` + `{file}` 模板执行 |
| C14 | registry_dashboard.py | `pathLink` L92、`bind` L103、新增 `openInEditor` | 路径操作对象 + Ctrl+悬停变色 + 错误 toast |
| C15 | registry_server.py | `do_GET`/`do_POST`（L154 起需读 body）、新增 3 个函数 | `/api/editor-config` GET/POST；原子写 `event_layer/editor_config.json` |
| C15 | registry_dashboard.py | `bind` L103、新增设置面板 DOM/JS | 设置面板 + 保存 |

## 明确待定项

- **跨机 deeplink / Remote-SSH：待定。** 本域不设计不实现，不增加任何字段/配置/代码；
  待架构师在后续阶段另行决策。
- progress.json 字段最终以 D2 的 `exp_progress` 实现为准；本规格按白名单容错读取。
