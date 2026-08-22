import { z } from "zod"
import { existsSync, readFileSync, writeFileSync, appendFileSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

const DEFAULT_CONFIG_PATH = path.join(homedir(), ".opencode", "hot-hooks.json")
const HOOK_LAYER_LOG = path.join(homedir(), ".agents", "hooks", "hook-layer.log")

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
  command?: string
  agent?: string
  callID?: string
  messageID?: string
  providerID?: string
  modelID?: string
  parts?: string
  [key: string]: string | undefined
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

function buildEnv(ctx: HookContext): Record<string, string> {
  const env: Record<string, string> = {}
  if (ctx.sessionID) env["HOT_HOOK_SESSION_ID"] = ctx.sessionID
  if (ctx.tool) env["HOT_HOOK_TOOL"] = ctx.tool
  if (ctx.command) env["HOT_HOOK_COMMAND"] = ctx.command
  if (ctx.agent) env["HOT_HOOK_AGENT"] = ctx.agent
  if (ctx.callID) env["HOT_HOOK_CALL_ID"] = ctx.callID
  if (ctx.messageID) env["HOT_HOOK_MESSAGE_ID"] = ctx.messageID
  if (ctx.providerID) env["HOT_HOOK_PROVIDER_ID"] = ctx.providerID
  if (ctx.modelID) env["HOT_HOOK_MODEL_ID"] = ctx.modelID
  if (ctx.parts) env["HOT_HOOK_PARTS"] = ctx.parts
  return env
}

function checkDeny(result: string): boolean {
  const s = result.trim().toLowerCase()
  return s === "deny" || s === "false" || s.includes("hot_hook_deny")
}

function parseMutation(result: string): Record<string, unknown> | null {
  const trimmed = result.trim()
  if (!trimmed.startsWith("{") || !trimmed.endsWith("}")) return null
  try {
    const p = JSON.parse(trimmed)
    return p && typeof p === "object" ? p : null
  } catch {
    return null
  }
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
  $: any,
  ctx: HookContext,
  callbacks?: { onDeny?(): void; onMutate?(result: string): void }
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
    try {
      const env = { ...process.env, ...buildEnv(ctx) }
      let result = ""
      if ($) {
        const output = await $`bash -c ${entry.command}`.env(env).quiet().nothrow()
        result = output.text().trim()
      }
      hookLog(hookName, `entry "${entry.id}" executed in ${Date.now() - started}ms, output=${result.length}B`)
      callbacks?.onMutate?.(result)
      if (checkDeny(result)) {
        hookLog(hookName, `entry "${entry.id}" DENIED`)
        callbacks?.onDeny?.()
      }
      if (entry.once) once.push(entry.id)
    } catch (e) {
      hookLog(hookName, `entry "${entry.id}" FAILED: ${e}`)
      console.error(`[hot-hook-shim] hook "${entry.id}" failed:`, e)
    }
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
    const $ = input.$ as any

    if (!existsSync(configPath)) {
      writeFileSync(configPath, JSON.stringify({ version: 1, hooks: {} }, null, 2) + "\n")
    }
    console.error(`[hot-hook-shim] ready, config: ${configPath}`)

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
      await runHooks("chat.message", configPath, $, {
        sessionID: input.sessionID,
        agent: input.agent,
        modelID: input.model?.modelID,
        providerID: input.model?.providerID,
        messageID: input.messageID,
        parts: JSON.stringify(partsSource),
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
      await runHooks("chat.params", configPath, $, {
        sessionID: input.sessionID, agent: input.agent,
      })
    }

    hooks["experimental.chat.system.transform"] = async (input: any, output: any) => {
      await runHooks("experimental.chat.system.transform", configPath, $, {
        sessionID: input.sessionID,
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseMutation(r)
          output.system = output.system || []
          if (p && Array.isArray(p.system)) output.system.push(...p.system)
          else if (p && typeof p.system === "string") output.system.push(p.system)
          else output.system.push(r)
        },
      })
    }

    hooks["chat.headers"] = async (input: any, _output: any) => {
      await runHooks("chat.headers", configPath, $, { sessionID: input.sessionID, agent: input.agent })
    }

    hooks["tool.execute.before"] = async (input: any, output: any) => {
      await runHooks("tool.execute.before", configPath, $, {
        sessionID: input.sessionID, tool: input.tool, callID: input.callID,
      }, {
        onMutate(r) {
          try {
            const p = JSON.parse(r)
            if (p.args) Object.assign(output.args, p.args)
          } catch {}
        },
      })
    }

    hooks["tool.execute.after"] = async (input: any, output: any) => {
      await runHooks("tool.execute.after", configPath, $, {
        sessionID: input.sessionID, tool: input.tool, callID: input.callID,
      }, {
        onMutate(r) {
          if (!r) return
          const p = parseMutation(r)
          if (p) {
            if (p.title !== undefined) output.title = p.title
            if (p.output !== undefined) output.output = (output.output || "") + "\n" + p.output
            if (p.metadata) Object.assign(output.metadata || (output.metadata = {}), p.metadata)
          } else {
            output.title = (output.title || "") + " " + r
          }
        },
      })
    }

    hooks["command.execute.before"] = async (input: any, _output: any) => {
      await runHooks("command.execute.before", configPath, $, {
        sessionID: input.sessionID, command: input.command,
      })
    }

    hooks["permission.ask"] = async (input: any, output: any) => {
      await runHooks("permission.ask", configPath, $, {
        sessionID: input.sessionID,
      }, { onDeny() { output.status = "deny" } })
    }

    hooks["shell.env"] = async (input: any, output: any) => {
      await runHooks("shell.env", configPath, $, {
        sessionID: input.sessionID,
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
