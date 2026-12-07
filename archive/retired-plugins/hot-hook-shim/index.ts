import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { existsSync, readFileSync, writeFileSync, appendFileSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

const DEFAULT_CONFIG_PATH = path.join(homedir(), ".opencode", "hot-hooks.json")
const HOOK_LAYER_LOG = path.join(homedir(), ".agents", "hooks", "hook-layer.log")
const HOOK_PROTOCOL_VERSION = 1
const HOOK_TIMEOUT_MS = 300_000
const HOOK_KILL_GRACE_MS = 2_000

function hookLog(scope: string, message: string) {
  const line = `[${new Date().toISOString()}][shim:${scope}] ${message}\n`
  try {
    appendFileSync(HOOK_LAYER_LOG, line)
  } catch {
    // 日志失败不影响 hook 主流程
  }
}

type HotHookEntry = {
  id: string
  command: string
  enabled?: boolean
  once?: boolean
  match?: Record<string, string>
}

type HotHookConfig = {
  version?: number
  hooks?: Record<string, HotHookEntry[]>
}

type HookContext = {
  sessionID?: string
  tool?: string
  agent?: string
  callID?: string
  messageID?: string
  providerID?: string
  modelID?: string
  input?: Record<string, unknown>
  [key: string]: unknown
}

type HookRequest = {
  version: number
  hook: string
  tool?: string
  input: Record<string, unknown>
  context: Record<string, unknown>
}

type HookCommandResult = {
  stdout: string
  stderr: string
  exitCode: number | null
  timedOut: boolean
}

function readConfig(configPath: string): HotHookConfig {
  try {
    if (!existsSync(configPath)) return { version: 1, hooks: {} }
    const raw = readFileSync(configPath, "utf-8")
    return JSON.parse(raw)
  } catch (e) {
    console.error("[hot-hook-shim] failed to read config:", e)
    return { version: 1, hooks: {} }
  }
}

function writeConfig(configPath: string, c: HotHookConfig): boolean {
  try {
    writeFileSync(configPath, JSON.stringify(c, null, 2) + "\n", "utf-8")
    return true
  } catch {
    return false
  }
}

function matchFilter(entry: HotHookEntry, ctx: HookContext): boolean {
  if (!entry.match) return true
  return Object.entries(entry.match).every(([k, v]) => ctx[k] === v)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value)
}

function withoutUndefined(values: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined))
}

function buildHookRequest(hookName: string, ctx: HookContext): HookRequest {
  return {
    version: HOOK_PROTOCOL_VERSION,
    hook: hookName,
    ...(ctx.tool ? { tool: ctx.tool } : {}),
    input: ctx.input || {},
    context: withoutUndefined({
      sessionID: ctx.sessionID,
      callID: ctx.callID,
      agent: ctx.agent,
      messageID: ctx.messageID,
      providerID: ctx.providerID,
      modelID: ctx.modelID,
    }),
  }
}

function parseJsonObject(result: string): Record<string, unknown> | null {
  const trimmed = result.trim()
  if (!trimmed.startsWith("{") || !trimmed.endsWith("}")) return null
  try {
    const p = JSON.parse(trimmed)
    return isRecord(p) ? p : null
  } catch {
    return null
  }
}

function checkDeny(result: string): boolean {
  const response = parseJsonObject(result)
  if (response?.decision === "deny") return true
  const s = result.trim().toLowerCase()
  return s === "deny" || s === "false" || s.includes("hot_hook_deny")
}

function denyReason(result: string): string | undefined {
  const response = parseJsonObject(result)
  return typeof response?.reason === "string" ? response.reason : undefined
}

function normalizeHookOutput(result: string): string {
  const response = parseJsonObject(result)
  if (!response || response.version !== HOOK_PROTOCOL_VERSION || !("decision" in response)) {
    return result
  }
  if (!("output" in response)) return ""
  if (typeof response.output === "string") return response.output
  try {
    return JSON.stringify(response.output)
  } catch {
    return ""
  }
}

class HookDeniedError extends Error {
  constructor(reason?: string) {
    super(reason || "hook denied")
    this.name = "HookDeniedError"
  }
}

function signalProcessGroup(pid: number | undefined, signal: NodeJS.Signals): void {
  if (!pid) return
  try {
    process.kill(-pid, signal)
  } catch {
    try {
      process.kill(pid, signal)
    } catch {}
  }
}

async function runHookCommand(
  command: string,
  env: Record<string, string | undefined>,
  request: HookRequest,
): Promise<HookCommandResult> {
  let payload: string
  try {
    payload = JSON.stringify(request) + "\n"
  } catch (error) {
    return {
      stdout: "",
      stderr: `failed to encode hook request: ${String(error)}`,
      exitCode: null,
      timedOut: false,
    }
  }

  let child: ReturnType<typeof spawn>
  try {
    child = spawn("bash", ["-c", command], {
      detached: true,
      env,
      stdio: ["pipe", "pipe", "pipe"],
    })
  } catch (error) {
    return {
      stdout: "",
      stderr: `failed to start hook: ${String(error)}`,
      exitCode: null,
      timedOut: false,
    }
  }

  return await new Promise<HookCommandResult>((resolve) => {
    let settled = false
    let timedOut = false
    let timeoutTimer: ReturnType<typeof setTimeout> | undefined
    let killTimer: ReturnType<typeof setTimeout> | undefined
    let stdout = ""
    let stderr = ""

    const finish = (exitCode: number | null) => {
      if (settled) return
      settled = true
      if (timeoutTimer) clearTimeout(timeoutTimer)
      if (killTimer) clearTimeout(killTimer)
      resolve({ stdout, stderr, exitCode, timedOut })
    }

    child.stdout?.on("data", (chunk: Buffer | string) => {
      stdout += chunk.toString()
    })
    child.stderr?.on("data", (chunk: Buffer | string) => {
      stderr += chunk.toString()
    })
    child.stdin?.on("error", (error) => {
      stderr += `hook stdin error: ${String(error)}\n`
    })
    child.on("error", (error) => {
      stderr += `hook process error: ${String(error)}\n`
      finish(null)
    })
    child.on("close", (exitCode) => finish(exitCode))

    timeoutTimer = setTimeout(() => {
      timedOut = true
      signalProcessGroup(child.pid, "SIGTERM")
      killTimer = setTimeout(() => signalProcessGroup(child.pid, "SIGKILL"), HOOK_KILL_GRACE_MS)
    }, HOOK_TIMEOUT_MS)

    child.stdin?.end(payload, "utf8")
  })
}

const supportedHooks = [
  "chat.message",
  "chat.params",
  "chat.headers",
  "tool.execute.before",
  "tool.execute.after",
  "command.execute.before",
  "permission.ask",
  "shell.env",
  "experimental.chat.system.transform",
] as const

async function runHooks(
  hookName: string,
  configPath: string,
  ctx: HookContext,
  callbacks?: { onDeny?(reason?: string): void; onMutate?(result: string): void }
) {
  const config = readConfig(configPath)
  const entries = config.hooks?.[hookName]
  if (!entries || entries.length === 0) {
    hookLog(hookName, "triggered, but NO entries configured in hot-hooks.json")
    return
  }
  hookLog(hookName, `triggered, ${entries.length} configured entries`)

  const once: string[] = []
  for (const entry of entries) {
    if (entry.enabled === false) {
      hookLog(hookName, `entry "${entry.id}" skipped (disabled)`)
      continue
    }
    if (!matchFilter(entry, ctx)) {
      hookLog(hookName, `entry "${entry.id}" skipped (match filter failed)`)
      continue
    }

    const started = Date.now()
    let result = ""
    try {
      const output = await runHookCommand(entry.command, process.env, buildHookRequest(hookName, ctx))
      if (output.timedOut) {
        hookLog(hookName, `entry "${entry.id}" timed out after ${HOOK_TIMEOUT_MS}ms`)
        console.error(`[hot-hook-shim] hook "${entry.id}" timed out after ${HOOK_TIMEOUT_MS}ms`)
        continue
      }
      if (output.stderr.trim()) {
        hookLog(hookName, `entry "${entry.id}" stderr=${output.stderr.trim().length}B`)
      }
      if (output.exitCode !== 0) {
        hookLog(hookName, `entry "${entry.id}" exited with code ${output.exitCode}`)
      }
      result = output.stdout.trim()
    } catch (e) {
      hookLog(hookName, `entry "${entry.id}" FAILED: ${e}`)
      console.error(`[hot-hook-shim] hook "${entry.id}" failed:`, e)
      continue
    }

    hookLog(hookName, `entry "${entry.id}" executed in ${Date.now() - started}ms, output=${result.length}B`)
    callbacks?.onMutate?.(normalizeHookOutput(result))
    if (checkDeny(result)) {
      const reason = denyReason(result)
      hookLog(hookName, `entry "${entry.id}" DENIED${reason ? `: ${reason}` : ""}`)
      if (callbacks?.onDeny) callbacks.onDeny(reason)
      else throw new HookDeniedError(reason)
    }
    if (entry.once) once.push(entry.id)
  }

  if (once.length > 0) {
    const c2 = readConfig(configPath)
    if (c2.hooks?.[hookName]) {
      c2.hooks[hookName] = c2.hooks[hookName].filter((e) => !once.includes(e.id))
      if (c2.hooks[hookName].length === 0) delete c2.hooks[hookName]
    }
    writeConfig(configPath, c2)
  }
}


// ---------------------------------------------------------------------------
// V2 entrypoint. 保留上面全部 helper/runHooks/协议不变，只把 V1 hook 映射到 V2 hook。
// 映射：
//   chat.message                        -> session.hook("prompt")      改 event.prompt
//   chat.params / system.transform      -> session.hook("context")     改 event.system
//   chat.headers                        -> session.hook("model.request")改 event.headers
//   tool.execute.before / after         -> tool.hook(...)
//   permission.ask                      -> permission.hook("evaluate")  deny→effect=deny
//   shell.env                           -> shell.hook("create.before")  改 event.env
//   hot-hook 管理工具                    -> ctx.tool.transform(editor.add)
// ---------------------------------------------------------------------------

const DEFAULT_CONFIG = JSON.stringify({ version: 1, hooks: {} }, null, 2) + "\n"

export default Plugin.define({
  id: "hot-hook-shim",
  async setup(ctx) {
    const configPath = (ctx.options?.configPath as string) || DEFAULT_CONFIG_PATH
    if (!existsSync(configPath)) writeFileSync(configPath, DEFAULT_CONFIG)
    console.error(`[hot-hook-shim] ready (v2), config: ${configPath}`)

    const pendingHints = new Map<string, string>()

    // ---- 管理工具 hot-hook ----
    await ctx.tool.transform((editor) => {
      editor.add({
        name: "hot-hook",
        description:
          "Manage hot hooks at runtime. list: show all hooks. add: add a hook (needs hook, id, command; optional match/once). remove/enable/disable: needs hook + id. reload: force re-read config. No session reload needed.",
        input: {
          type: "object",
          properties: {
            action: { type: "string", enum: ["list", "add", "remove", "enable", "disable", "reload"] },
            hook: { type: "string", enum: supportedHooks as unknown as string[] },
            id: { type: "string" },
            command: { type: "string" },
            match: { type: "object", additionalProperties: { type: "string" } },
            once: { type: "boolean" },
          },
          required: ["action"],
          additionalProperties: false,
        },
        async execute(input) {
          const args = input as any
          const c = readConfig(configPath)
          c.hooks = c.hooks || {}
          switch (args.action) {
            case "list": {
              const lines: string[] = []
              for (const [name, entries] of Object.entries(c.hooks)) {
                lines.push(`[${name}]`)
                for (const e of entries as HotHookEntry[]) {
                  const f: string[] = []
                  if (e.enabled === false) f.push("disabled")
                  if (e.once) f.push("once")
                  if (e.match) f.push(`match=${JSON.stringify(e.match)}`)
                  lines.push(`  ${e.id}: ${e.command}${f.length ? " (" + f.join(",") + ")" : ""}`)
                }
              }
              return { content: lines.length ? lines.join("\n") : "(no hot hooks)" }
            }
            case "add": {
              if (!args.hook || !args.id || !args.command) return { content: "need hook, id, command" }
              const entry: HotHookEntry = { id: args.id, command: args.command, enabled: true }
              if (args.once) entry.once = true
              if (args.match) entry.match = args.match
              c.hooks[args.hook] = c.hooks[args.hook] || []
              const idx = c.hooks[args.hook].findIndex((e) => e.id === args.id)
              if (idx >= 0) c.hooks[args.hook][idx] = entry
              else c.hooks[args.hook].push(entry)
              writeConfig(configPath, c)
              return { content: `[${args.hook}] +${args.id}` }
            }
            case "remove": {
              if (!args.hook || !args.id) return { content: "need hook, id" }
              if (!c.hooks[args.hook]) return { content: "none" }
              c.hooks[args.hook] = c.hooks[args.hook].filter((e) => e.id !== args.id)
              if (!c.hooks[args.hook].length) delete c.hooks[args.hook]
              writeConfig(configPath, c)
              return { content: `[${args.hook}] -${args.id}` }
            }
            case "enable":
            case "disable": {
              if (!args.hook || !args.id) return { content: "need hook, id" }
              const fnd = c.hooks[args.hook]?.find((e) => e.id === args.id)
              if (!fnd) return { content: "not found" }
              fnd.enabled = args.action === "enable"
              writeConfig(configPath, c)
              return { content: `[${args.hook}] ${args.id} ${args.action}d` }
            }
            case "reload":
              return { content: "ok" }
            default:
              return { content: "?" }
          }
        },
      })
    })

    // ---- chat.message -> prompt ----
    await ctx.session.hook("prompt", async (event) => {
      const parts = Array.isArray((event.prompt as any)?.files) ? (event.prompt as any).files : []
      await runHooks("chat.message", configPath, {
        sessionID: event.sessionID,
        messageID: event.messageID,
        input: { text: event.prompt?.text, parts },
      }, {
        onMutate(r) {
          if (!r) return
          let p: any = null
          try { p = JSON.parse(r) } catch { return }
          if (typeof p?.text === "string") event.prompt.text = p.text
          if (Array.isArray(p?.files)) (event.prompt as any).files = p.files
        },
      })
    })

    // ---- chat.params + system.transform -> context ----
    await ctx.session.hook("context", async (event) => {
      await runHooks("chat.params", configPath, { sessionID: event.sessionID, agent: event.agent })
      await runHooks("experimental.chat.system.transform", configPath, { sessionID: event.sessionID }, {
        onMutate(r) {
          if (!r) return
          const p = parseJsonObject(r)
          const push = (t: string) => event.system.push({ type: "text", text: t } as any)
          if (p && Array.isArray(p.system)) p.system.forEach((s: any) => push(typeof s === "string" ? s : JSON.stringify(s)))
          else if (p && typeof p.system === "string") push(p.system)
          else push(r)
        },
      })
    })

    // ---- chat.headers -> model.request ----
    await ctx.session.hook("model.request", async (event) => {
      await runHooks("chat.headers", configPath, {
        sessionID: event.sessionID, agent: event.agent,
        providerID: event.model?.providerID, modelID: (event.model as any)?.modelID ?? (event.model as any)?.id,
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseJsonObject(r)
          if (p && p.headers && typeof p.headers === "object") Object.assign(event.headers, p.headers)
        },
      })
    })

    // ---- tool.execute.before ----
    await ctx.tool.hook("execute.before", async (event) => {
      const args = isRecord((event as any).input) ? ((event as any).input as Record<string, unknown>) : {}
      try {
        await runHooks("tool.execute.before", configPath, {
          sessionID: event.sessionID, tool: event.tool, callID: event.id, input: args,
        }, {
          onMutate(r) {
            try {
              const p = JSON.parse(r)
              if (p.args && isRecord((event as any).input)) Object.assign((event as any).input, p.args)
              if (typeof p.hint === "string" && p.hint && event.id) pendingHints.set(String(event.id), p.hint)
            } catch {}
          },
        })
      } catch (e) {
        if (event.id) pendingHints.delete(String(event.id))
        throw e
      }
    })

    // ---- tool.execute.after ----
    await ctx.tool.hook("execute.after", async (event) => {
      if (event.status !== "completed") return
      const result: any = (event as any).result ?? ((event as any).result = {})
      await runHooks("tool.execute.after", configPath, {
        sessionID: event.sessionID, tool: event.tool, callID: event.id,
        input: { args: (event as any).input },
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseJsonObject(r)
          if (p) {
            if (p.title !== undefined) result.title = p.title
            if (p.output !== undefined) result.content = ((result.content as string) || "") + "\n" + p.output
            if (p.metadata) Object.assign(result.metadata || (result.metadata = {}), p.metadata)
          } else {
            result.content = ((result.content as string) || "") + " " + r
          }
        },
      })
      const hint = event.id ? pendingHints.get(String(event.id)) : undefined
      if (hint) {
        pendingHints.delete(String(event.id))
        result.content = ((result.content as string) || "") + "\n" + hint
      }
    })

    // ---- permission.ask -> permission.evaluate ----
    await ctx.permission.hook("evaluate", async (event) => {
      if (event.effect !== "ask") return
      await runHooks("permission.ask", configPath, { sessionID: event.sessionID }, {
        onDeny(reason) {
          event.effect = "deny"
          if (reason) event.message = reason
        },
      })
    })

    // ---- shell.env -> shell.create.before ----
    await ctx.shell.hook("create.before", async (event) => {
      await runHooks("shell.env", configPath, {
        sessionID: (event as any).sessionID,
        input: { cwd: event.cwd },
      }, {
        onMutate(r) {
          try {
            const p = JSON.parse(r)
            if (p.env && typeof p.env === "object") Object.assign(event.env, p.env)
          } catch {}
        },
      })
    })
  },
})
