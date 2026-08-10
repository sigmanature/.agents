import { readFileSync, existsSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"
import { spawnSync } from "node:child_process"
import { tool } from "@opencode-ai/plugin"

const PORT_FILE = path.join(homedir(), ".config", "opencode", "vscode-highlight.port")
const TIMEOUT_MS = 8000

type HighlightTarget = { path: string; startLine: number; endLine?: number }

async function postToExtension(payload: unknown): Promise<any> {
  const portRaw = readFileSync(PORT_FILE, "utf-8").trim()
  const port = Number(portRaw)
  if (!port) throw new Error("extension port not ready")
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
  try {
    const res = await fetch(`http://127.0.0.1:${port}/highlight`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    })
    return await res.json()
  } finally {
    clearTimeout(timer)
  }
}

function fallbackOpen(target: HighlightTarget) {
  const args = [`--goto`, `${target.path}:${target.startLine}`, `--reuse-window`]
  const r = spawnSync("code", args, { timeout: TIMEOUT_MS, encoding: "utf-8" })
  if (r.status !== 0) throw new Error(`code --goto failed: ${r.stderr || r.error?.message || r.status}`)
}

export const VscodeHighlightPlugin = async () => {
  return {
    tool: {
      vscode_highlight: tool({
        description: [
          "Open the given source files in VS Code and highlight the specified line ranges.",
          "Use this when summarizing code: for every important code fragment in your summary, ",
          "call this tool with the fragment's absolute file path and 1-based line range, ",
          "so the user can visually inspect the exact code you are describing.",
          "path MUST be an absolute path. startLine/endLine are 1-based inclusive. ",
          "A new call replaces all previously highlighted ranges.",
        ].join(""),
        args: {
          files: tool.schema
            .array(
              tool.schema.object({
                path: tool.schema.string().describe("absolute path of the source file"),
                startLine: tool.schema.number().describe("1-based first line to highlight"),
                endLine: tool.schema.number().optional().describe("1-based last line to highlight (defaults to startLine)"),
              }),
            )
            .min(1),
        },
        async execute(args: { files: HighlightTarget[] }) {
          if (!existsSync(PORT_FILE)) {
            const message =
              "VS Code highlight extension is not available: no port file at " +
              PORT_FILE +
              ". Install/restart the opencode-code-highlight extension in VS Code, or fall back to plain line references."
            return { output: message }
          }

          try {
            const result = await postToExtension({ files: args.files })
            const done = (result?.results || []).filter((r: any) => r.ok).length
            const failed = (result?.results || []).filter((r: any) => !r.ok)
            const lines = done
              ? `Highlighted ${done} file(s) in VS Code.`
              : "No files were highlighted in VS Code."
            const errors = failed.map((r: any) => `  - ${r.path}: ${r.error}`).join("\n")
            return { output: lines + (errors ? `\nFailed:\n${errors}` : "") }
          } catch (e: any) {
            try {
              // Degrade to code --goto (cursor positioning only, no highlight)
              for (const f of args.files) fallbackOpen(f)
              return {
                output:
                  "Extension POST failed (" +
                  String(e?.message || e) +
                  "); fell back to `code --goto` for cursor positioning only.",
              }
            } catch (e2: any) {
              return {
                output:
                  "Extension POST failed (" +
                  String(e?.message || e) +
                  ") and `code --goto` fallback also failed: " +
                  String(e2?.message || e2),
              }
            }
          }
        },
      }),
    },
  }
}
