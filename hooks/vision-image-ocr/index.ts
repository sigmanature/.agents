// Vision image OCR plugin: replaces image parts in user messages with
// OCR + description text using the vision model vision model.
// Native persistent implementation of the hot-hook "vision-image-ocr".

import { appendFileSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { homedir, tmpdir } from "node:os"
import path from "node:path"

const HOOK_SCRIPT = "/home/nzzhao/.agents/mcps/internal_vision_hook.py"
const HOOK_LAYER_LOG = path.join(homedir(), ".agents", "hooks", "hook-layer.log")

function hookLog(message: string) {
  const line = `[${new Date().toISOString()}][plugin:vision-image-ocr] ${message}\n`
  try {
    appendFileSync(HOOK_LAYER_LOG, line)
  } catch {
    // 日志失败不影响插件主流程
  }
}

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

function replaceImagePartsWithError(parts: any[], reason: string) {
  for (let index = 0; index < parts.length; index += 1) {
    const part = parts[index]
    if (!part || part.type !== "file" || typeof part.mime !== "string" || !part.mime.startsWith("image/")) {
      continue
    }
    parts[index] = {
      id: part.id,
      sessionID: part.sessionID,
      messageID: part.messageID,
      type: "text",
      text: `【图片识别失败】\n图片来源: ${part.filename || "clipboard image"}\n识图 hook 未能处理这张图片，已将图片替换为文字提示，避免 OpenCode 再次解析失败。\n原因: ${reason}`,
    }
  }
}

export const VisionImageOcrPlugin = async (ctx: any) => {
  const $ = ctx.$
  hookLog("plugin factory loaded")
  return {
    "chat.message": async (_input: any, output: any) => {
      const parts: any[] =
        (Array.isArray(output?.parts) && output.parts) ||
        (Array.isArray(output?.message?.parts) && output.message.parts) ||
        []
      hookLog(`chat.message fired, parts=${parts.length}`)
      if (!parts.length || !hasImageParts(parts)) {
        hookLog("no image parts found, skip")
        return
      }
      hookLog(`image parts found (${parts.filter((p) => p.type === "file" && p.mime?.startsWith("image/")).length}), calling ${HOOK_SCRIPT}`)

      try {
        // 环境变量传大 JSON 会触发 execve E2BIG（单参数超 128KiB，剪贴板截图
        // base64 常达数百 KB），改用临时文件传递 parts。
        const tmpDir = mkdtempSync(path.join(tmpdir(), "opencode-vision-"))
        const partsFile = path.join(tmpDir, "parts.json")
        writeFileSync(partsFile, JSON.stringify(parts))
        const result = await $`python3 ${HOOK_SCRIPT}`
          .env({ HOT_HOOK_PARTS_FILE: partsFile })
          .quiet()
          .nothrow()
        rmSync(tmpDir, { recursive: true, force: true })
        if (result.exitCode !== 0) {
          replaceImagePartsWithError(parts, `识图脚本退出码 ${result.exitCode}`)
          hookLog(`script exited=${result.exitCode}, replaced image parts with failure text`)
          return
        }
        const raw = result.text().trim()
        hookLog(`script output=${raw.length}B`)
        if (!raw) {
          replaceImagePartsWithError(parts, "识图脚本没有返回结果")
          hookLog("empty script output, replaced image parts with failure text")
          return
        }
        const parsed = JSON.parse(raw)
        const newParts = Array.isArray(parsed?.parts) ? parsed.parts : parsed?.message?.parts
        if (!Array.isArray(newParts)) {
          replaceImagePartsWithError(parts, "识图脚本返回的数据格式无效")
          hookLog("script output not JSON-mutable, replaced image parts with failure text")
          return
        }
        // opencode 后续直接用 parts 数组的同一个引用，必须原地替换（splice）
        parts.splice(0, parts.length, ...newParts)
        hookLog(`replaced ${newParts.length} parts with OCR text`)
      } catch (e: any) {
        hookLog(`FAILED: ${e?.message ?? String(e)}`)
        replaceImagePartsWithError(parts, e?.message ?? String(e))
      }
    },
  }
}
