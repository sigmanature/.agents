import { z } from "zod"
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

export default {
  id: "hot-hook-shim",
  server: async (input: any, options?: Record<string, unknown>) => {
    const configPath = (options?.configPath as string) || DEFAULT_CONFIG_PATH

    if (!existsSync(configPath)) {
      writeFileSync(configPath, JSON.stringify({ version: 1, hooks: {} }, null, 2) + "\n")
    }
    console.error(`[hot-hook-shim] ready, config: ${configPath}`)

    const pendingHints = new Map<string, string>()

    const hooks: any = {
      dispose: async () => {},
    }

    hooks.tool = {
      "hot-hook": (() => {
        const action = z.enum(["list", "add", "remove", "enable", "disable", "reload"])
        const schema = z.object({
          action,
          hook: z.enum(supportedHooks).optional(),
          id: z.string().optional(),
          command: z.string().optional(),
          match: z.record(z.string()).optional(),
          once: z.boolean().optional(),
        })
        return {
          description: "Manage hot hooks at runtime. list: show all hooks. add: add a hook (needs hook, id, command; optional match/once). remove/enable/disable: needs hook + id. reload: force re-read config. No session reload needed.",
          args: schema.shape,
          async execute(args: any) {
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
                return lines.length ? lines.join("\n") : "(no hot hooks)"
              }
              case "add": {
                if (!args.hook || !args.id || !args.command) return "need hook, id, command"
                const entry: HotHookEntry = { id: args.id, command: args.command, enabled: true }
                if (args.once) entry.once = true
                if (args.match) entry.match = args.match
                c.hooks[args.hook] = c.hooks[args.hook] || []
                const idx = c.hooks[args.hook].findIndex((e) => e.id === args.id)
                if (idx >= 0) c.hooks[args.hook][idx] = entry
                else c.hooks[args.hook].push(entry)
                writeConfig(configPath, c)
                return `[${args.hook}] +${args.id}`
              }
              case "remove": {
                if (!args.hook || !args.id) return "need hook, id"
                if (!c.hooks[args.hook]) return "none"
                c.hooks[args.hook] = c.hooks[args.hook].filter((e) => e.id !== args.id)
                if (!c.hooks[args.hook].length) delete c.hooks[args.hook]
                writeConfig(configPath, c)
                return `[${args.hook}] -${args.id}`
              }
              case "enable":
              case "disable": {
                if (!args.hook || !args.id) return "need hook, id"
                const f = c.hooks[args.hook]?.find((e) => e.id === args.id)
                if (!f) return "not found"
                f.enabled = args.action === "enable"
                writeConfig(configPath, c)
                return `[${args.hook}] ${args.id} ${args.action}d`
              }
              case "reload":
                return "ok"
              default:
                return "?"
            }
          },
        }
      })(),
    }

    hooks["chat.message"] = async (input: any, output: any) => {
      const partsSource =
        (Array.isArray(output?.parts) && output.parts) ||
        (Array.isArray(output?.message?.parts) && output.message.parts) ||
        []
      await runHooks("chat.message", configPath, {
        sessionID: input.sessionID,
        agent: input.agent,
        modelID: input.model?.modelID,
        providerID: input.model?.providerID,
        messageID: input.messageID,
        input: { parts: partsSource },
      }, {
        onMutate(r) {
          if (!r) return
          let p: any = null
          try { p = JSON.parse(r) } catch { return }
          const newParts = Array.isArray(p?.parts) ? p.parts : p?.message?.parts
          if (!Array.isArray(newParts)) return
          // opencode 后续直接用 parts 数组的同一个引用，必须原地替换（splice）
          // 而不能重新赋值 output.parts
          let target: any[] = partsSource
          if (!Array.isArray(target)) {
            if (!output.message || typeof output.message !== "object") output.message = {}
            target = output.message.parts = []
            if (output.parts === undefined) output.parts = target
          }
          target.splice(0, target.length, ...newParts)
        },
      })
    }

    hooks["chat.params"] = async (input: any, _output: any) => {
      await runHooks("chat.params", configPath, {
        sessionID: input.sessionID, agent: input.agent,
      })
    }

    hooks["experimental.chat.system.transform"] = async (input: any, output: any) => {
      await runHooks("experimental.chat.system.transform", configPath, {
        sessionID: input.sessionID,
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseJsonObject(r)
          output.system = output.system || []
          if (p && Array.isArray(p.system)) output.system.push(...p.system)
          else if (p && typeof p.system === "string") output.system.push(p.system)
          else output.system.push(r)
        },
      })
    }

    hooks["chat.headers"] = async (input: any, _output: any) => {
      await runHooks("chat.headers", configPath, { sessionID: input.sessionID, agent: input.agent })
    }

    hooks["tool.execute.before"] = async (input: any, output: any) => {
      const args = isRecord(output?.args) ? output.args : {}
      try {
        await runHooks("tool.execute.before", configPath, {
          sessionID: input.sessionID, tool: input.tool, callID: input.callID,
          input: args,
        }, {
          onMutate(r) {
            try {
              const p = JSON.parse(r)
              if (p.args) Object.assign(output.args, p.args)
              if (typeof p.hint === "string" && p.hint && input.callID) {
                pendingHints.set(input.callID, p.hint)
              }
            } catch {}
          },
        })
      } catch (e) {
        if (input.callID) pendingHints.delete(input.callID)
        throw e
      }
    }

    hooks["tool.execute.after"] = async (input: any, output: any) => {
      await runHooks("tool.execute.after", configPath, {
        sessionID: input.sessionID, tool: input.tool, callID: input.callID,
        input: { args: input.args },
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseJsonObject(r)
          if (p) {
            if (p.title !== undefined) output.title = p.title
            if (p.output !== undefined) output.output = (output.output || "") + "\n" + p.output
            if (p.metadata) Object.assign(output.metadata || (output.metadata = {}), p.metadata)
          } else {
            output.title = (output.title || "") + " " + r
          }
        },
      })
      const hint = input.callID ? pendingHints.get(input.callID) : undefined
      if (hint) {
        pendingHints.delete(input.callID)
        output.output = (output.output || "") + "\n" + hint
      }
    }

    hooks["command.execute.before"] = async (input: any, _output: any) => {
      await runHooks("command.execute.before", configPath, {
        sessionID: input.sessionID,
        input: { command: input.command, arguments: input.arguments },
      })
    }

    hooks["permission.ask"] = async (input: any, output: any) => {
      await runHooks("permission.ask", configPath, {
        sessionID: input.sessionID,
      }, { onDeny() { output.status = "deny" } })
    }

    hooks["shell.env"] = async (input: any, output: any) => {
      await runHooks("shell.env", configPath, {
        sessionID: input.sessionID,
        callID: input.callID,
        input: { cwd: input.cwd },
      }, {
        onMutate(r) {
          try {
            const p = JSON.parse(r)
            if (p.env) Object.assign(output.env, p.env)
          } catch {}
        },
      })
    }

    return hooks
  },
}
