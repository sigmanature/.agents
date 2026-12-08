// V2 port of hooks/no-sleep.
// The shell tool is called "shell" in V2; the rule is installed as a session
// instruction entry instead of a synthetic prompt round-trip.

import { log } from "../lib/v2"

const RULE = `## 禁止用 sleep 轮询等待日志

在 bash 命令中禁止使用 \`sleep\` 做轮询等待（例如 \`sleep 5 && tail -f x.log\`、\`for i in ...; do sleep 1; done\`、\`sleep 10; cat log\`）。

这类命令会被插件在工具执行前直接拦截并报错，不会被执行，请立即换用下面的方式：

- 等待日志出现：\`timeout 60 tail -F <日志路径>\`
- 或者直接读取日志文件（Read 工具 / \`cat\` / \`tail\`），不要先 sleep 再读。
- 需要给命令限时兜底时用 \`timeout <秒数> <目标命令>\`，禁止裸 sleep。

注意：拦截只针对 bash 命令中的 sleep 命令；在 edit / write / 聊天文本里提到 sleep 是正常内容，不会被拦截。`

// Only a sleep invocation counts. Matching at command position (start, after a
// separator, after do/then/else) keeps file names such as "no-sleep/index.ts"
// and quoted prose from tripping the guard.
const SLEEP_AT_COMMAND = /(?:^|[;&|()\n{}]|\b(?:do|then|else|elif)\b)\s*sleep\d*(?=[\s;&|)`}\n]|$)/
const SLEEP_AFTER_TIMEOUT = /\btimeout\s+\S+\s+sleep\d*(?=[\s;&|)`}\n]|$)/

function isSleepCommand(cmd: string): boolean {
  const stripped = cmd
    .replace(/"[^"]*"/g, '""')
    .replace(/'[^']*'/g, "''")
    .replace(/`[^`]*`/g, "``")
  return SLEEP_AT_COMMAND.test(stripped) || SLEEP_AFTER_TIMEOUT.test(stripped)
}

export default {
  id: "agents.no-sleep",
  async setup(ctx: any) {
    await ctx.shell.hook("create.before", (event: any) => {
      const command = typeof event.command === "string" ? event.command : ""
      if (!command.trim() || !isSleepCommand(command)) return
      log("no-sleep", "blocked", { cmd: command.slice(0, 300) })
      throw new Error(
        `[NoSleep] bash 命令含 sleep，已拦截：${command.slice(0, 200)}。禁止用 sleep 轮询等待日志；改用 timeout + tail -F，或直接读取日志。`,
      )
    })

    await ctx.session.hook("prompt", async (event: any) => {
      try {
        await ctx.session.instructions.entry.put({
          sessionID: event.sessionID,
          key: "agents.no-sleep",
          value: RULE,
        })
      } catch (error) {
        log("no-sleep", "instruction entry failed", String(error))
      }
    })
  },
}
