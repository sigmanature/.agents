import { appendFileSync, mkdirSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

const HOOK_DIR = path.join(homedir(), ".agents", "hooks", "session-titler")
const LOG_FILE = path.join(HOOK_DIR, "session-titler.log")

const MAX_TITLE_LEN = 60
const FORK_SUFFIX_RE = / \(fork #\d+\)$/
const DEFAULT_TITLE_RE =
  /^(?:New session|Child session) - \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z(?: \(fork #\d+\))?$/

// 合成消息文本前缀：这些文本由其他 hook 或系统注入，不代表用户真实意图，
// 不能用作会话标题（agreement-reminder 会在每个新会话注入第一条用户消息）。
const SYNTHETIC_TEXT_PREFIXES = [
  "## CRITICAL: AGENTS.md Compliance",
  "Note: The user opened the file",
]

type PartLike = { type?: string; text?: string; synthetic?: boolean }

function log(message: string, extra?: unknown) {
  try {
    mkdirSync(HOOK_DIR, { recursive: true })
    const suffix = extra === undefined ? "" : " " + JSON.stringify(extra)
    appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${message}${suffix}\n`, "utf-8")
  } catch {
    // 日志失败不影响主流程
  }
}

function isDefaultSessionTitle(title: string | undefined): boolean {
  return typeof title === "string" && DEFAULT_TITLE_RE.test(title)
}

function sanitizeSessionTitle(raw: string): string {
  return raw.replace(/\s+/g, " ").trim().slice(0, MAX_TITLE_LEN).trim()
}

function extractTitleText(parts: PartLike[] | undefined): string | undefined {
  for (const part of parts ?? []) {
    if (!part || part.type !== "text" || part.synthetic) continue
    const text = typeof part.text === "string" ? part.text.trim() : ""
    if (!text) continue
    if (SYNTHETIC_TEXT_PREFIXES.some((prefix) => text.startsWith(prefix))) continue
    return text
  }
  return undefined
}

export const SessionTitlerPlugin = async ({ client }: { client: any }) => {
  return {
    "chat.message": async (input: any, output: any) => {
      try {
        const sessionID: string | undefined = input?.sessionID
        if (!sessionID) return
        if (output?.message?.role !== "user") return

        // 只处理仍处于默认标题的会话：绝不覆盖已有标题（含用户手动重命名）。
        const session = await client.session.get({ path: { id: sessionID } })
        const currentTitle: string | undefined = session?.data?.title
        if (!isDefaultSessionTitle(currentTitle)) return

        // 取第一条用户真实文本（跳过系统/插件注入的合成 part）。
        const text = extractTitleText(output?.parts)
        if (!text) return

        const title = sanitizeSessionTitle(text)
        if (!title) return

        // fork 会话保留 "(fork #N)" 后缀，便于区分。
        const forkSuffix = currentTitle!.match(FORK_SUFFIX_RE)?.[0] ?? ""
        const nextTitle = title + forkSuffix
        if (nextTitle === currentTitle) return

        await client.session.update({ path: { id: sessionID }, body: { title: nextTitle } })
        log("renamed", { sessionID, title: nextTitle })
      } catch (error) {
        log("error", {
          sessionID: input?.sessionID,
          message: error instanceof Error ? error.message : String(error),
        })
      }
    },
  }
}
