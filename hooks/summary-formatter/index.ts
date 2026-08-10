const MARKER = "[summary-formatter]"

const SEARCH_INTENT_PATTERNS = [
  /搜索代码/,
  /查代码/,
  /找代码/,
  /搜(一)?下.*(代码|实现|源码|函数|接口)/,
  /代码(的)?实现/,
  /源码(在|是|分析|解读|找)/,
  /实现细节/,
  /调用链/,
  /调用关系/,
  /调用路径/,
  /穷尽搜索/,
  /递归搜索/,
  /网上(搜索|查|找)/,
  /上网查/,
  /搜索网上/,
  /上网搜/,
  /理清.*(代码|实现)/,
  /搞明白.*(代码|实现)/,
]

const CODE_PATTERNS = [
  /#include\s*[<"]/,
  /\bint\s+main\s*\(/,
  /\bstruct\s+\w+\s*\{/,
  /\b(public|private|protected)\s+(static\s+)?(class|void|int|String|boolean)\b/,
  /\bimport\s+(java|android|com\.|org\.)/,
  /\bfn\s+\w+\s*\(/,
  /\bpub\s+(fn|struct|enum|trait|impl)\b/,
  /\buse\s+[\w:]+::/,
  /\b(void|int|char|long|unsigned|static|typedef|enum|union)\b/,
  /\bclass\s+\w+\s*\{/,
  /\bdef\s+\w+\s*\(/,
  /\breturn\s+[^;]+;/,
  /\.c\b/,
  /\.java\b/,
  /\.rs\b/,
]

const INSTRUCTION =
  `检测到代码/搜索上下文，强制要求：

1. 穷尽搜索：沿调用链与引用链递归搜索（grep 全部出现点 + read 相关文件），
   直到彻底理清代码细节为止，不得在首次匹配后就停止。
2. 最终总结使用详细模式：找回的代码必须附带上下文代码片段
   （文件路径:行号 + 关键代码块），并且必须解释要直观易懂、逻辑清晰。
3. 总结中每个重要代码片段，必须调用 vscode_highlight 工具在 VSCode 中打开
   对应文件并高亮这些代码行（path 用绝对路径，startLine/endLine 为 1 起始闭区间），
   让用户能直接看到你正在讲解的代码。`

function containsCode(text: string): boolean {
  if (!text) return false
  let hits = 0
  for (const p of CODE_PATTERNS) {
    if (p.test(text) && ++hits >= 2) return true
  }
  return false
}

function hasSearchIntent(text: string): boolean {
  if (!text) return false
  return SEARCH_INTENT_PATTERNS.some((p) => p.test(text))
}

function messageText(message: any): string {
  if (!message) return ""
  if (typeof message === "string") return message
  const content = message.content
  if (typeof content === "string") return content
  if (Array.isArray(content))
    return content
      .map((p: any) => (typeof p === "string" ? p : p?.text ?? ""))
      .filter(Boolean)
      .join("\n")
  return ""
}

export const SummaryFormatterPlugin = async (ctx: any) => {
  const intentCache = new Map<string, boolean>()

  return {
    "tool.execute.after": async (input: any, output: any) => {
      const text = [
        output?.output,
        output?.metadata,
        output?.title,
      ]
        .filter((f) => f !== undefined && f !== null)
        .map((f) => (typeof f === "string" ? f : JSON.stringify(f)))
        .join("\n")
      if (text.includes(MARKER)) return
      if (!containsCode(text)) return
      output.title = (output.title || "") + " " + MARKER + " " + INSTRUCTION
    },

    "chat.params": async (input: any, _output: any) => {
      const sessionID = input?.sessionID
      if (!sessionID) return
      intentCache.set(sessionID, hasSearchIntent(messageText(input?.message)))
    },

    "experimental.chat.system.transform": async (input: any, output: any) => {
      const sessionID = input?.sessionID
      if (!sessionID || !intentCache.get(sessionID)) return
      output.system = output.system || []
      if (output.system.some((s: string) => s.includes(MARKER))) return
      output.system.push(`${MARKER} ${INSTRUCTION}`)
    },
  }
}
