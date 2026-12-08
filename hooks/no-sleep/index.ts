import type { Plugin } from "@opencode-ai/plugin"

const SESSION_PROMPT = `## 禁止用 sleep 轮询等待日志

在 bash 命令中禁止使用 \`sleep\` 做轮询等待（例如 \`sleep 5 && tail -f x.log\`、\`for i in ...; do sleep 1; done\`、\`sleep 10; cat log\`）。

这类命令会被插件在工具执行前直接拦截并报错，不会被执行，请立即换用下面的方式：

- 等待日志出现：\`timeout 60 tail -F <日志路径>\`
- 或者直接读取日志文件（Read 工具 / \`cat\` / \`tail\`），不要先 sleep 再读。
- 需要给命令限时兜底时用 \`timeout <秒数> <目标命令>\`，禁止裸 sleep。

注意：拦截只针对 bash 命令中的 sleep 命令；在 edit / write / 聊天文本里提到 sleep 是正常内容，不会被拦截。`

const SLEEP_RE = /\bsleep\d*\b/

function isSleepCommand(cmd: string): boolean {
  const stripped = cmd
    .replace(/"[^"]*"/g, '""')
    .replace(/'[^']*'/g, "''")
    .replace(/`[^`]*`/g, "``")
  return SLEEP_RE.test(stripped)
}

export const NoSleepPlugin: Plugin = async ({ client }: { client: any }) => {
  return {
    event: async ({ event }: { event: any }) => {
      if (event.type !== "session.created") return

      const sessionID = event.properties?.sessionID || event.properties?.id
      if (!sessionID) return

      try {
        await client.session.prompt({
          path: { id: sessionID },
          body: {
            noReply: true,
            parts: [{ type: "text", text: SESSION_PROMPT }],
          },
        })
      } catch {
        // session 可能还没就绪，工具拦截兜底仍然生效
      }
    },

    "tool.execute.before": async (input, output) => {
      if (input.tool !== "bash") return

      const args = (output.args ?? {}) as Record<string, unknown>
      const cmd = typeof args.command === "string" ? args.command : typeof args.cmd === "string" ? args.cmd : ""
      if (!cmd.trim()) return
      if (!isSleepCommand(cmd)) return

      throw new Error(
        `[NoSleep] bash 命令含 sleep，已拦截：${cmd.slice(0, 200)}。禁止用 sleep 轮询等待日志；改用 timeout + tail -F，或直接读取日志。`
      )
    },
  }
}

export default NoSleepPlugin
