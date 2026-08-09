---
name: lark
version: 2.0.0
description: "飞书/Lark 全家桶统一入口（基于 lark-cli）：文档 Docx/Wiki、电子表格 Sheets、多维表格 Base、云盘 Drive、即时通讯 IM、日历 Calendar、视频会议 VC/妙记 Minutes/纪要 Note、任务 Task、审批 Approval、邮件 Mail、Markdown、幻灯片 Slides、画板 Whiteboard、知识库 Wiki、OKR、考勤、妙搭 Apps、事件订阅 Event、原生 OpenAPI 探索、自定义 Skill 制作。当用户提到飞书、Lark、妙记、审批、日程、待办、文档链接（docx/wiki/sheets/base URL 或 token）、发消息、查聊天记录、看会议、收邮件等任何飞书操作时使用；路由依据是 URL 路径模式和 token，而不是域名（doubao.com 也按 token 路由）。认证/权限/scope 问题先走本入口。"
metadata:
  requires:
    bins: ["lark-cli"]
---

# Lark 飞书统一入口

基于 `lark-cli` 操作飞书全部资源。**先看下面的路由表确定领域，再读取对应领域的 README.md（和其 references/ 子文档）执行操作，不要凭空猜命令。**

## 前置条件（执行任何 lark 操作前，MUST 先 Read 本文件）

**CRITICAL — 执行具体操作前，按领域读取 [`domains/<领域>/README.md`](domains/) 下对应文档；认证、权限、`--as` 身份选择、exit-10 高风险确认、`_notice`、JSON 信封判断等通用规则必须先读 [`domains/shared/README.md`](domains/shared/README.md)。**

## 路由表：用户意图 → 领域

| 用户意图 / 触发词 | 领域 README（先读这个） | 补充 |
|---|---|---|
| 文档编辑/创建/读取（Docx、Wiki 文档、思维笔记、`/docx/`、`/wiki/` URL 或 token） | [`domains/doc/README.md`](domains/doc/README.md) | 嵌入的表格/Base/画板先提 token 再切领域 |
| 电子表格（`/sheets/` URL/token、创建/读写/样式/图表/公式） | [`domains/sheets/README.md`](domains/sheets/README.md) | |
| 多维表格 Base（建表/字段/记录/视图/表单/仪表盘） | [`domains/base/README.md`](domains/base/README.md) | |
| 云盘云存储 Drive（上传/下载/文件夹/移动/权限/评论/版本） | [`domains/drive/README.md`](domains/drive/README.md) | |
| 消息/群聊/卡片/表情/feed（发消息、搜聊天记录、拉成员） | [`domains/im/README.md`](domains/im/README.md) | |
| 日历/日程/会议室/忙闲 | [`domains/calendar/README.md`](domains/calendar/README.md) | |
| 视频会议搜索/纪要产物/参会人（已结束会议） | [`domains/vc/README.md`](domains/vc/README.md) | 领域边界必读 `vc/references/vc-domain-boundaries.md` |
| 会中：机器人入会/离会/会中事件/消息 | [`domains/vc-agent/README.md`](domains/vc-agent/README.md) | |
| 妙记 Minutes（搜索/音视频/逐字稿/产物） | [`domains/minutes/README.md`](domains/minutes/README.md) | |
| 纪要 Note 直查（已知 note_id） | [`domains/note/README.md`](domains/note/README.md) | |
| 任务/待办/清单/任务智能体 | [`domains/task/README.md`](domains/task/README.md) | 非审批类待办 |
| 审批（待办/单据/实例/同意拒绝转交） | [`domains/approval/README.md`](domains/approval/README.md) | 审批≠任务，先判审批再走 task |
| 邮件（起草/发送/回复/转发/收信规则/收件箱） | [`domains/mail/README.md`](domains/mail/README.md) | |
| Markdown 文件（创建/查看/编辑/patch/比较） | [`domains/markdown/README.md`](domains/markdown/README.md) | |
| 幻灯片（创建/编辑/替换页面/媒体） | [`domains/slides/README.md`](domains/slides/README.md) | |
| 画板 Whiteboard（查询/更新/导出/DLS 编辑） | [`domains/whiteboard/README.md`](domains/whiteboard/README.md) | |
| 知识库 Wiki（空间/节点/移动/删除） | [`domains/wiki/README.md`](domains/wiki/README.md) | |
| OKR（周期/目标/关键结果/进展/对齐） | [`domains/okr/README.md`](domains/okr/README.md) | |
| 考勤打卡记录 | [`domains/attendance/README.md`](domains/attendance/README.md) | |
| 妙搭 Apps（应用创建/部署/DB/日志/环境变量/开放 API） | [`domains/apps/README.md`](domains/apps/README.md) | |
| 通讯录（姓名↔open_id/部门/邮箱） | [`domains/contact/README.md`](domains/contact/README.md) | |
| 事件订阅/实时消费（stream NDJSON） | [`domains/event/README.md`](domains/event/README.md) | |
| 原生 OpenAPI 探索（CLI 未封装的接口） | [`domains/openapi-explorer/README.md`](domains/openapi-explorer/README.md) | |
| 制作自定义 lark skill | [`domains/skill-maker/README.md`](domains/skill-maker/README.md) | |
| 汇总某时间范围会议纪要/周报 | [`domains/workflow-meeting-summary/README.md`](domains/workflow-meeting-summary/README.md) | 组合 vc/note/drive |
| 今日/本周日程+待办摘要 | [`domains/workflow-standup-report/README.md`](domains/workflow-standup-report/README.md) | 组合 calendar/task |

**路由判断**：先按 URL 路径模式（`/docx/`、`/wiki/`、`/sheets/`、`/base/`、`/drive/` 等）或 token 定位资源类型，再按上表选领域；不确定时先读 shared 再查对应领域。

## 通用规则速查（详细见 [`domains/shared/README.md`](domains/shared/README.md)）

- **身份**：默认 `--as user`（用户个人资源）；bot 只看 bot 自己的资源。权限不足按 `permission_violations`/`console_url`/`hint` 处理：user 用 `lark-cli auth login --scope "<missing_scope>"`，bot 引导去开发者后台。
- **认证分两步（split-flow）**：先 `lark-cli auth login --scope "xxx" --no-wait --json` 拿 `verification_url` + `device_code` → 转二维码（`lark-cli auth qrcode`，PNG 优先）给用户 → 用户授权后**你亲自**执行 `lark-cli auth login --device-code <device_code>`。禁止缓存 verification_url/device_code，禁止同一轮里展示 URL 后立刻阻塞轮询。
- **URL 处理**：URL 是不可修改的 opaque string，不改编码/拼接；命令输出的 verification/console URL 必须转二维码展示。
- **成功判断**：用 `ok == true` 或退出码 0，不要用 `code == 0`（错误信封里才有 `error.code`）。
- **高风险写操作（exit 10）**：出现 `confirmation_required` 时向用户确认，同意后在原始 argv 末尾追加 `--yes` 重试；禁止静默加 `--yes`、禁止 `sh -c` 拼接。可用 `--dry-run` 预览。
- **安全**：禁止明文输出 appSecret/accessToken；文件路径参数只接受相对路径；写入/删除前确认用户意图。
- **`_notice`**：不把 `_notice.update` 复制为主要答案；需要干净 JSON 时前缀 `LARKSUITE_CLI_NO_UPDATE_NOTIFIER=1 LARKSUITE_CLI_NO_SKILLS_NOTIFIER=1`。

## 目录结构说明

```
lark/
├── SKILL.md            ← 本文件（总入口 + 路由）
└── domains/
    ├── shared/         ← 认证/权限/安全/exit-10 通用规则（必读）
    ├── <领域>/README.md  ← 领域入口（原独立 skill 的 SKILL.md）
    └── <领域>/references/ ← 领域子文档（按需读取）
```

各领域原独立 skill 已合并进本 skill；路由到领域后按 README.md 指引读取 references/ 子文档。查找具体命令时优先用 references（第一信息源），未覆盖再用 `lark-cli <service> --help` / `lark-cli schema <service.resource.method>` 补充。
