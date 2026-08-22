import { readFileSync, existsSync, appendFileSync, mkdirSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"
import { spawnSync } from "node:child_process"
import { tool } from "@opencode-ai/plugin"

const PORT_FILE = path.join(homedir(), ".config", "opencode", "vscode-highlight.port")
const LOG_FILE = path.join(homedir(), ".config", "opencode", "vscode-highlight.log")
const TIMEOUT_MS = 8000

type HighlightTarget = { path: string; startLine: number; endLine?: number }

const MANDATORY_RULE = [
  "## MANDATORY RULE: vscode_highlight usage",
  "You MUST call the `vscode_highlight` tool whenever your reply explains, summarizes, walks through, or references specific code (a function, a file, a line range, a call chain, or a data flow). Not calling it when code is explained is a violation.",
  "When you explain a code path or call chain spanning multiple files, you MUST highlight EVERY key code fragment of the ENTIRE chain in a SINGLE call: the entry point / caller, every intermediate handler / helper / filter, and the final exit / completion site. Highlighting only one or two fragments of a chain is a violation.",
  "Call requirements: batch ALL files into one `files` array; paths MUST be absolute; startLine/endLine are 1-based inclusive; a new call replaces all previously highlighted ranges.",
  "If the `vscode_highlight` tool is not present in your current toolset (e.g. subagent sessions), ignore this rule.",
].join("\n")

function log(message: string, extra?: unknown) {
  const suffix = extra === undefined ? "" : " " + JSON.stringify(extra)
  const line = `[${new Date().toISOString()}] [oc-plugin] ${message}${suffix}`
  try {
    mkdirSync(path.dirname(LOG_FILE), { recursive: true })
    appendFileSync(LOG_FILE, line + "\n", "utf-8")
  } catch {}
}

async function postToExtension(payload: unknown): Promise<any> {
  const portRaw = readFileSync(PORT_FILE, "utf-8").trim()
  const port = Number(portRaw)
  if (!port) throw new Error("extension port not ready")
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
  const t0 = Date.now()
  try {
    log("post", { port, url: "/highlight" })
    const res = await fetch(`http://127.0.0.1:${port}/highlight`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    })
    const data = await res.json()
    log("post-ok", { port, tookMs: Date.now() - t0, status: res.status })
    return data
  } catch (e: any) {
    log("post-error", { port, tookMs: Date.now() - t0, error: String(e?.message || e) })
    throw e
  } finally {
    clearTimeout(timer)
  }
}

function fallbackOpen(target: HighlightTarget) {
  log("fallback-open", { path: target.path, line: target.startLine })
  const args = [`--goto`, `${target.path}:${target.startLine}`, `--reuse-window`]
  const r = spawnSync("code", args, { timeout: TIMEOUT_MS, encoding: "utf-8" })
  if (r.status !== 0) throw new Error(`code --goto failed: ${r.stderr || r.error?.message || r.status}`)
}

export const VscodeHighlightPlugin = async () => {
  return {
    tool: {
      vscode_highlight: tool({
        description: [
          "MANDATORY tool. Open the given source files in VS Code and highlight the specified line ranges.",
          "You MUST call this tool when summarizing, explaining, or referencing code: for every important code fragment in your summary, ",
          "call this tool with the fragment's absolute file path and 1-based inclusive line range.",
          "When explaining a chain spanning multiple files, highlight EVERY key fragment of the ENTIRE chain (entry -> intermediate -> exit) in this single call.",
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
          log("tool-call", { files: args.files.map((f) => ({ path: f.path, startLine: f.startLine, endLine: f.endLine })) })
          if (!existsSync(PORT_FILE)) {
            const message =
              "VS Code highlight extension is not available: no port file at " +
              PORT_FILE +
              ". Install/restart the opencode-code-highlight extension in VS Code, or fall back to plain line references."
            log("no-port-file", { portFile: PORT_FILE })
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
            log("tool-done", { done, failed: failed.length })
            return { output: lines + (errors ? `\nFailed:\n${errors}` : "") }
          } catch (e: any) {
            log("fallback-start", { error: String(e?.message || e) })
            try {
              // Degrade to code --goto (cursor positioning only, no highlight)
              for (const f of args.files) fallbackOpen(f)
              log("fallback-ok", { count: args.files.length })
              return {
                output:
                  "Extension POST failed (" +
                  String(e?.message || e) +
                  "); fell back to `code --goto` for cursor positioning only.",
              }
            } catch (e2: any) {
              log("fallback-error", { error: String(e2?.message || e2) })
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
    "experimental.chat.system.transform": async (_input: any, output: any) => {
      output.system.push(MANDATORY_RULE)
      log("system-rule-injected", { ruleLen: MANDATORY_RULE.length, systemLen: output.system.length })
    },
    "experimental.session.compacting": async (_input: any, output: any) => {
      output.context.push(
        "## vscode_highlight mandatory rule (MUST persist after compaction)\n\n" + MANDATORY_RULE,
      )
    },
  }
}
