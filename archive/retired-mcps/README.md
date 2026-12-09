# Retired MCPs

## 2026-12-08: vision、lark

两套 stdio MCP 已从 `~/.config/opencode-v2/opencode.json` 的 `mcp.servers` 移除，
由 `feishu` MCP 承担飞书/Lark 相关能力（`lark` 原本就是 disabled）。

| 文件 | 说明 |
|---|---|
| `vision-mcp.json` | 原视觉 MCP 清单（已从 `mcps/` 移出，防止 `install_mcps.py --all` 重新装回） |
| `lark.json`、`lark_mcp_entry.sh`、`lark_probe.py` | 原飞书/Lark MCP 清单与入口 |

`mcps/vision_server.py` 与 `mcps/vision_hook.py` **保留原位**：
`hooks/vision-image-ocr` 直接 import server 模块调用视觉接口，与 MCP 传输层无关。
