// Vision image OCR plugin: replaces image parts in user messages with
// OCR + description text using the vision model vision model.
// Native persistent implementation of the hot-hook "vision-image-ocr".

const HOOK_SCRIPT = "/home/nzzhao/.agents/mcps/internal_vision_hook.py"

function hasImageParts(parts: any[]): boolean {
  return parts.some(
    (p) =>
      p &&
      typeof p === "object" &&
      p.type === "file" &&
      typeof p.mime === "string" &&
      p.mime.startsWith("image/"),
  )
}

export const VisionImageOcrPlugin = async (ctx: any) => {
  const $ = ctx.$
  return {
    "chat.message": async (_input: any, output: any) => {
      const parts: any[] =
        (Array.isArray(output?.parts) && output.parts) ||
        (Array.isArray(output?.message?.parts) && output.message.parts) ||
        []
      if (!parts.length || !hasImageParts(parts)) return

      try {
        const result = await $`python3 ${HOOK_SCRIPT}`
          .env({ HOT_HOOK_PARTS: JSON.stringify(parts) })
          .quiet()
          .nothrow()
        const raw = result.text().trim()
        if (!raw) return
        const parsed = JSON.parse(raw)
        const newParts = Array.isArray(parsed?.parts) ? parsed.parts : parsed?.message?.parts
        if (!Array.isArray(newParts)) return
        // opencode 后续直接用 parts 数组的同一个引用，必须原地替换（splice）
        parts.splice(0, parts.length, ...newParts)
      } catch {
        // 识别失败时保持原始 parts 不变
      }
    },
  }
}
