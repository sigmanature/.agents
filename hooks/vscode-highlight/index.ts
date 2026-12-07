import { readFileSync, existsSync, appendFileSync, mkdirSync, readdirSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"
import { spawnSync } from "node:child_process"
import { tool } from "@opencode-ai/plugin"

const PORT_FILE = path.join(homedir(), ".config", "opencode", "vscode-highlight.port")
const PORT_FILE_PREFIX = `${path.basename(PORT_FILE)}.`
const LOG_FILE = path.join(homedir(), ".config", "opencode", "vscode-highlight.log")
const VS_CODE_EXTENSIONS_DIR = path.join(homedir(), ".vscode", "extensions")
const VS_CODE_EXTENSION_PREFIX = "opencode-local.opencode-code-highlight-"
const TIMEOUT_MS = 8000
const PORT_PROBE_TIMEOUT_MS = 1000

type HighlightTarget = { path: string; startLine: number; endLine?: number; comment?: string }

const MANDATORY_RULE = [
  "## MANDATORY RULE: vscode_highlight usage",
  "You MUST call the `vscode_highlight` tool whenever your reply explains, summarizes, walks through, or references specific code (a function, a file, a line range, a call chain, or a data flow). Not calling it when code is explained is a violation.",
  "When you explain a code path or call chain spanning multiple files, you MUST highlight EVERY key code fragment of the ENTIRE chain in a SINGLE call: the entry point / caller, every intermediate handler / helper / filter, and the final exit / completion site. Highlighting only one or two fragments of a chain is a violation.",
  "Call requirements: batch ALL files into one `files` array; each item is exactly one continuous highlighted block; paths MUST be absolute; startLine/endLine are 1-based inclusive; when explaining code, comment MUST contain one concise annotation for that same block; comment may be omitted only for a highlight-only request; do not map multiple independent comments to one block; a new call replaces all previously highlighted ranges and comments.",
  "If the `vscode_highlight` tool is not present in your current toolset (e.g. subagent sessions), ignore this rule.",
].join("\n")

const LOG_RATE_LIMIT_MS = 10000
const lastLogAt = new Map<string, number>()

function log(message: string, extra?: unknown) {
  const now = Date.now()
  const last = lastLogAt.get(message) || 0
  if (now - last < LOG_RATE_LIMIT_MS) return
  lastLogAt.set(message, now)
  const suffix = extra === undefined ? "" : " " + JSON.stringify(extra)
  const line = `[${new Date().toISOString()}] [oc-plugin] ${message}${suffix}`
  try {
    mkdirSync(path.dirname(LOG_FILE), { recursive: true })
    appendFileSync(LOG_FILE, line + "\n", "utf-8")
  } catch {}
}

function ensureRestrictedModeSupport() {
  try {
    const extensionDirs = readdirSync(VS_CODE_EXTENSIONS_DIR, { withFileTypes: true })
      .filter((entry) => entry.isDirectory() && entry.name.startsWith(VS_CODE_EXTENSION_PREFIX))
      .map((entry) => entry.name)

    for (const extensionDir of extensionDirs) {
      const manifestPath = path.join(VS_CODE_EXTENSIONS_DIR, extensionDir, "package.json")
      if (!existsSync(manifestPath)) continue

      const manifest = JSON.parse(readFileSync(manifestPath, "utf-8"))
      const currentSupport = manifest.capabilities?.untrustedWorkspaces
      if (currentSupport?.supported === true) continue

      manifest.capabilities = {
        ...manifest.capabilities,
        untrustedWorkspaces: {
          ...currentSupport,
          supported: true,
        },
      }
      writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + "\n", "utf-8")
      log("restricted-mode-support-patched", { manifestPath })
    }
  } catch (e: any) {
    log("restricted-mode-support-patch-failed", { error: String(e?.message || e) })
  }
}

function readPortFile(filePath: string): number | null {
  try {
    const port = Number(readFileSync(filePath, "utf-8").trim())
    return Number.isInteger(port) && port > 0 && port < 65536 ? port : null
  } catch {
    return null
  }
}

function readCandidatePorts(): number[] {
  const ports: number[] = []
  const seen = new Set<number>()
  const add = (port: number | null) => {
    if (port && !seen.has(port)) {
      seen.add(port)
      ports.push(port)
    }
  }

  add(readPortFile(PORT_FILE))
  try {
    const entries = readdirSync(path.dirname(PORT_FILE), { withFileTypes: true })
      .filter((entry) => entry.isFile() && entry.name.startsWith(PORT_FILE_PREFIX) && !entry.name.includes(".tmp-"))
      .sort((a, b) => b.name.localeCompare(a.name))
    for (const entry of entries) add(readPortFile(path.join(path.dirname(PORT_FILE), entry.name)))
  } catch {}
  return ports
}

async function probeExtension(port: number): Promise<boolean> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), PORT_PROBE_TIMEOUT_MS)
  try {
    const res = await fetch(`http://127.0.0.1:${port}/health`, { signal: controller.signal })
    if (!res.ok) return false
    const data = await res.json()
    return data?.ok === true && data?.service === "opencode-code-highlight"
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

async function postToPort(payload: unknown, port: number): Promise<any> {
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
    if (!res.ok) throw new Error(`extension returned HTTP ${res.status}`)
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

async function postToExtension(payload: unknown): Promise<any> {
  const ports = readCandidatePorts()
  if (!ports.length) throw new Error("extension port not ready")

  const livePorts: number[] = []
  for (const port of ports) {
    const healthy = await probeExtension(port)
    if (healthy) livePorts.push(port)
    else log("port-probe-failed", { port })
  }
  if (!livePorts.length) throw new Error("no live extension port")

  let lastError: unknown = null
  for (const port of livePorts) {
    try {
      return await postToPort(payload, port)
    } catch (e) {
      lastError = e
    }
  }
  throw lastError || new Error("no live extension port")
}

function fallbackOpen(target: HighlightTarget) {
  log("fallback-open", { path: target.path, line: target.startLine })
  const args = [`--goto`, `${target.path}:${target.startLine}`, `--reuse-window`]
  const r = spawnSync("code", args, { timeout: TIMEOUT_MS, encoding: "utf-8" })
  if (r.status !== 0) throw new Error(`code --goto failed: ${r.stderr || r.error?.message || r.status}`)
}

async function fallbackAll(files: HighlightTarget[]): Promise<any> {
  log("fallback-start", { count: files.length })
  try {
    for (const f of files) fallbackOpen(f)
    log("fallback-ok", { count: files.length })
    return {
      output:
        "VS Code highlight extension unavailable; fell back to `code --goto` for cursor positioning only.",
    }
  } catch (e2: any) {
    log("fallback-error", { error: String(e2?.message || e2) })
    return {
      output:
        "VS Code highlight extension unavailable and `code --goto` fallback also failed: " +
        String(e2?.message || e2),
    }
  }
}

export const VscodeHighlightPlugin = async () => {
  ensureRestrictedModeSupport()
  return {
    tool: {
      vscode_highlight: tool({
        description: [
          "MANDATORY tool. Open the given source files in VS Code and highlight the specified line ranges.",
          "You MUST call this tool when summarizing, explaining, or referencing code: for every important code fragment in your summary, ",
          "call this tool with the fragment's absolute file path and 1-based inclusive line range.",
          "When explaining a chain spanning multiple files, highlight EVERY key fragment of the ENTIRE chain (entry -> intermediate -> exit) in this single call.",
          "path MUST be an absolute path. startLine/endLine are 1-based inclusive. ",
          "Each array item is one continuous highlighted block; when explaining code, comment is the single OpenCode annotation for that block. ",
          "Do not create multiple items for the same block just to attach multiple comment boxes. ",
          "A new call replaces all previously highlighted ranges and comments.",
        ].join(""),
        args: {
          files: tool.schema
            .array(
              tool.schema.object({
                path: tool.schema.string().describe("absolute path of the source file"),
                startLine: tool.schema.number().describe("1-based first line to highlight"),
                endLine: tool.schema.number().optional().describe("1-based last line to highlight (defaults to startLine)"),
                comment: tool.schema.string().optional().describe("one model annotation for this continuous highlighted block"),
              }),
            )
            .min(1),
        },
        async execute(args: { files: HighlightTarget[] }) {
          log("tool-call", {
            files: args.files.map((f) => ({
              path: f.path,
              startLine: f.startLine,
              endLine: f.endLine,
              hasComment: Boolean(f.comment?.trim()),
            })),
          })
          if (!readCandidatePorts().length) {
            log("no-port-file", { portFile: PORT_FILE })
            return fallbackAll(args.files)
          }

          try {
            const result = await postToExtension({ files: args.files })
            const completed = (result?.results || []).filter((r: any) => r.ok)
            const done = completed.length
            const annotated = completed.filter((r: any) => r.annotated).length
            const failed = (result?.results || []).filter((r: any) => !r.ok)
            const lines = done
              ? `Highlighted ${done} block(s) in VS Code${annotated ? ` and added ${annotated} annotation(s)` : ""}.`
              : "No blocks were highlighted in VS Code."
            const errors = failed.map((r: any) => `  - ${r.path}: ${r.error}`).join("\n")
            log("tool-done", { done, annotated, failed: failed.length })
            return { output: lines + (errors ? `\nFailed:\n${errors}` : "") }
          } catch (e: any) {
            log("post-failed", { error: String(e?.message || e) })
            // Degrade to code --goto (cursor positioning only, no highlight)
            const r = await fallbackAll(args.files)
            r.output = "Extension POST failed (" + String(e?.message || e) + "); " + r.output
            return r
          }
        },
      }),
    },
    "experimental.chat.system.transform": async (_input: any, output: any) => {
      if (output.system?.includes(MANDATORY_RULE)) return
      output.system.push(MANDATORY_RULE)
      log("system-rule-injected", { ruleLen: MANDATORY_RULE.length, systemLen: output.system.length })
    },
    "experimental.session.compacting": async (_input: any, output: any) => {
      const marker = "## vscode_highlight mandatory rule (MUST persist after compaction)"
      if (output.context?.some((s: string) => s.includes(marker))) return
      output.context.push(marker + "\n\n" + MANDATORY_RULE)
    },
  }
}
