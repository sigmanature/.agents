// Shared helpers for the V2 ports of ~/.agents/hooks.
//
// The Python hot hooks keep their original protocol: one JSON request on stdin,
// one JSON response on stdout. This module only adapts the V2 event objects to
// that protocol and appends model-visible text to tool results.

import { appendFileSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { spawn } from "node:child_process"
import path from "node:path"

export const AGENTS = "/home/nzzhao/.agents"
const LOG_FILE = path.join(AGENTS, "plugins-v2", "plugin.log")

export function log(tag: string, message: string, extra?: unknown): void {
  const suffix = extra === undefined ? "" : " " + safeJson(extra)
  try {
    mkdirSync(path.dirname(LOG_FILE), { recursive: true })
    appendFileSync(LOG_FILE, `[${new Date().toISOString()}] [${tag}] ${message}${suffix}\n`, "utf-8")
  } catch {
    // logging must never break a hook
  }
}

function safeJson(value: unknown): string {
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

/** First non-empty path-like field of a tool input. */
export function argPath(args: Record<string, unknown> | undefined): string {
  if (!args) return ""
  for (const key of ["filePath", "file_path", "path", "file"]) {
    const value = args[key]
    if (typeof value === "string" && value) return value
  }
  return ""
}

/** V2 tool name → the name the Python hooks were written against. */
export function legacyToolName(tool: string): string {
  return tool === "shell" ? "bash" : tool
}

export interface PyResult {
  data: unknown
  stdout: string
  stderr: string
  code: number | null
}

/** Run a Python hook with a JSON request on stdin. Fail-open: never throws. */
export function runPy(
  script: string,
  payload: unknown,
  options: { args?: string[]; timeoutMs?: number; env?: Record<string, string> } = {},
): Promise<PyResult> {
  const timeoutMs = options.timeoutMs ?? 90_000
  return new Promise((resolve) => {
    let child
    try {
      child = spawn("python3", [script, ...(options.args ?? [])], {
        stdio: ["pipe", "pipe", "pipe"],
        env: { ...process.env, ...(options.env ?? {}) },
      })
    } catch (error) {
      log("py", `spawn failed: ${script}`, String(error))
      resolve({ data: null, stdout: "", stderr: String(error), code: null })
      return
    }

    let stdout = ""
    let stderr = ""
    let settled = false
    const finish = (code: number | null) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (stderr.trim()) log("py.stderr", path.basename(script), stderr.trim().slice(0, 1200))
      const text = stdout.trim()
      let data: unknown = null
      if (text) {
        try {
          data = JSON.parse(text)
        } catch {
          log("py.badjson", path.basename(script), text.slice(0, 300))
        }
      }
      resolve({ data, stdout: text, stderr, code })
    }

    const timer = setTimeout(() => {
      log("py.timeout", path.basename(script), timeoutMs)
      try {
        child.kill("SIGKILL")
      } catch {}
      finish(null)
    }, timeoutMs)

    child.on("error", (error) => {
      stderr += String(error)
      finish(null)
    })
    child.stdout.on("data", (chunk) => {
      stdout += String(chunk)
    })
    child.stderr.on("data", (chunk) => {
      stderr += String(chunk)
    })
    child.on("close", (code) => finish(code))
    try {
      child.stdin.end(JSON.stringify(payload))
    } catch (error) {
      log("py", `stdin failed: ${script}`, String(error))
      finish(null)
    }
  })
}

/**
 * Append text the model will see to a successful tool result.
 * V2 results carry a `content` array; shell results also mirror it in `output.output`.
 */
export function appendResultText(event: any, text: string): boolean {
  const result = event?.result
  if (!result || !text) return false
  let done = false
  if (Array.isArray(result.content)) {
    result.content.push({ type: "text", text })
    done = true
  }
  if (result.output && typeof result.output === "object" && typeof result.output.output === "string") {
    result.output.output += "\n\n" + text
    done = true
  }
  if (!done && typeof result.content === "string") {
    result.content += "\n\n" + text
    done = true
  }
  return done
}

/** Read a JSON state file, returning `fallback` on any error. */
export function readJsonFile(file: string, fallback: any): any {
  try {
    return JSON.parse(readFileSync(file, "utf-8"))
  } catch {
    return fallback
  }
}

/** Write a JSON state file atomically; fail-open. */
export function writeJsonFile(file: string, value: unknown): void {
  try {
    mkdirSync(path.dirname(file), { recursive: true })
    const tmp = file + ".tmp"
    writeFileSync(tmp, JSON.stringify(value), "utf-8")
    renameSync(tmp, file)
  } catch {
    // state is best-effort
  }
}
