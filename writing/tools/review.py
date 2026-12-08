#!/usr/bin/env python3
"""review.py -- 独立模型审稿：通用母本 + 场景规范 + 例子库，三层规范合并成一份审阅依据。

由 `ws review <场景> <文件>` 调用。不依赖任何 agent：只需要本机能访问内部模型网关。

模型与密钥（默认值沿用原 report-gate，没有换模型）：
  WRITING_REVIEW_MODEL     默认 gemini-3.8-flash
  WRITING_REVIEW_URL       默认内部 gemini 网关
  WRITING_REVIEW_API_KEY   默认读 ~/.local/share/opencode/auth.json 的 Internal-Google.key
  WRITING_REVIEW_THINKING  初审的思考 token 预算，默认 0（关闭）
  WRITING_VERIFY_THINKING  复核的思考 token 预算，默认 1024
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
import urllib.request
from pathlib import Path

WRITING_DIR = Path(__file__).resolve().parent.parent
STANDARD_FILE = WRITING_DIR / "STANDARD.md"
EXAMPLES_FILE = WRITING_DIR / "EXAMPLES.tsv"
SCENES_DIR = WRITING_DIR / "scenes"
AUTH_FILE = Path.home() / ".local/share/opencode/auth.json"

MODEL = os.environ.get("WRITING_REVIEW_MODEL", "gemini-3.8-flash")
URL = os.environ.get(
    "WRITING_REVIEW_URL",
    "http://internal-gateway.invalid/gemini/v1beta/models/{model}:generateContent",
)
THINKING = int(os.environ.get("WRITING_REVIEW_THINKING", "0"))
VERIFY_THINKING = int(os.environ.get("WRITING_VERIFY_THINKING", "1024"))
HTTP_TIMEOUT = 240
MAX_DRAFT_CHARS = 60_000
MAX_OUTPUT_TOKENS = 8192

ROLE = """你是技术写作的审稿人，不是作者。只输出问题，不重写正文，不补充没给出的事实，不夸奖。"""

HINTS = """## 审阅补充提示

下面几类问题最容易漏掉，逐段对照：

1. 后置补丁的变体。除了“这是因为”“为什么呢”，还包括句尾的“是为了……”“原因是……”“这样写避免了……”“有 N 个收益”“之所以……”，以及先给结论、再补一句理由的段落。判断标准只有一条：解释某个事实的理由，出现在这个事实之后。
   - 不算问题：理由或约束放在前面，再顺着推出结论的写法。“因为”“所以”“因此”本身不构成问题，只看先后顺序：
     - 正确（约束在前）：“zram 的压缩发生在内存回收路径上，此时申请内存可能失败，所以 zram 创建压缩流时一次性分配 workspace。”
     - 正确（目的在前）：“为了让 SeqDef 保持 8 字节，两个长度各占 16 位。”
     - 有问题（理由在后）：“两个长度各占 16 位，是为了让 SeqDef 保持 8 字节。”
   - 报告前先自检：被你引用的那句话里，理由是否真的出现在它所解释的事实之后？理由在前就不要报。
2. 否定式对照：先立一个没人提出过的说法再推翻（“不是 X，而是 Y”“X 而不是 Y”“并非 X”）。陈述事实的否定句（“帧里没有校验和”）不算。
3. 规范外泄：正文里出现描述写作方法本身的句子，例如“前一部分的结论是后一部分的前提”“每个字段按同一顺序讲：存什么、为什么、在图里的位置”。这些属于规范，不属于读者要读的内容。
4. 图文脱节：正文用到的变量或区间，图里找不到对应位置，或图里的元素正文从未点名。
5. 概念悬空：一句话里连续出现多个未解释的符号或字段名。
6. 承接断裂：冒号或逗号把两个判断硬接在一起，前一句没有引出后一句。典型是“动作 + 冒号 + 判断”，例如“协助完成这项工作里的测试：小样本冷启动数据波动大”——冒号后没有解释“测试”，而是另起一个判断。判断方法：冒号前的成分（测试/实验/分析/工作）是否被后文解释、列举或定义？如果后文是结论或现象，改成句号另起一句，并用“测试中观察到”“据此”“然而”“因此”承接（U14）。

每条问题都要能指到稿子里的原句。拿不准是不是问题时，宁可不报。"""

OUTPUT_FORMAT = """## 输出格式

只输出一张 Markdown 表格，按严重程度排序，最多 20 条：

| 等级 | 层 | 位置 | 原句（前 40 字） | 违反的规则 | 建议改法 |

- 等级：
  - blocker：违反通用规范的核心原则（后置补丁、概念悬空、推导跳步、图文两张皮），或违反场景规范里“严禁/禁止”的条目；
  - major：违反通用规范第 4 节核查清单的某一项，或场景规范里“必须”的条目；
  - minor：措辞、句子过长、可读性。
- 层：通用 / 场景 / 例子库（稿中的句式与某个例子的反例相同时，写例子编号）。
- 位置：章节标题或小节号，不写行号。
- 违反的规则：写规则编号或小节名，如 U11、模式一、T2。
- 建议改法：一句话说明怎么重排，不要整段重写。
- 没有问题就只输出 PASS。不要输出规范原文，不要输出审阅过程。"""


def scenes() -> list[str]:
    return sorted(p.stem for p in SCENES_DIR.glob("*.md"))


def load_examples(scene: str) -> list[dict[str, str]]:
    if not EXAMPLES_FILE.exists():
        return []
    with EXAMPLES_FILE.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    return [r for r in rows if r.get("scene") in (scene, "common", "", None)]


def build_system_prompt(scene: str) -> str:
    standard = STANDARD_FILE.read_text(encoding="utf-8")
    scene_file = SCENES_DIR / f"{scene}.md"
    scene_text = scene_file.read_text(encoding="utf-8") if scene_file.exists() else "（该场景没有专属规范）"
    ex_lines = []
    for ex in load_examples(scene):
        ex_lines.append(
            f"[{ex.get('id')} | 规则 {ex.get('rule')}]\n"
            f"❌ {ex.get('before')}\n"
            f"原因：{ex.get('why_bad')}\n"
            f"✅ {ex.get('after')}"
        )
    examples = "\n\n".join(ex_lines) if ex_lines else "（暂无）"
    return (
        f"{ROLE}\n\n"
        f"审阅依据分三层，违反哪一层就标哪一层。\n\n"
        f"# 第一层：通用规范（STANDARD.md 全文）\n\n{standard}\n\n"
        f"# 第二层：场景规范（{scene}）\n\n{scene_text}\n\n"
        f"# 第三层：已确认的例子\n\n{examples}\n\n"
        f"{HINTS}\n\n{OUTPUT_FORMAT}"
    )


def api_key() -> str:
    key = os.environ.get("WRITING_REVIEW_API_KEY")
    if key:
        return key
    data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    return data["Internal-Google"]["key"]


def call_model(system: str, draft: str, thinking: int | None = None, json_out: bool = False) -> str:
    gen = {
        "temperature": 0.2,
        "maxOutputTokens": MAX_OUTPUT_TOKENS,
        "thinkingConfig": {"thinkingBudget": THINKING if thinking is None else thinking},
    }
    if json_out:
        gen["responseMimeType"] = "application/json"
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": draft}]}],
        "generationConfig": gen,
    }
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                URL.format(model=MODEL),
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key()},
            )
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                data = json.load(resp)
            parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            if text:
                return text
            last_err = RuntimeError("模型返回空内容")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(2)
    raise RuntimeError(f"审稿模型调用失败：{last_err}")


LEVELS = ("blocker", "major", "minor")

VERIFY_ROLE = """你是复核员。审稿人对稿件提出了若干条问题，你逐条判断它是否成立，只输出 JSON，不输出别的。

复核方法，对每一条：
1. 在稿件里找到被引用的原句，连同前后文一起读。
2. 按上面三层规范和“审阅补充提示”重新判断，不要因为审稿人说了就认。
3. 如果问题是“理由后置”，必须先做顺序核对：写出被解释的事实是什么、理由是什么、谁在前。只有理由在事实之后才成立；理由在前（“……，所以……”“为了……，……”）不成立。
4. 如果问题是“否定式对照”，只有先立一个没人提出过的说法再推翻它才成立；陈述事实的否定句不成立。
5. 引用的句子在稿件里找不到，或者审稿人的描述与原句不符，判为不成立。

输出一个 JSON 数组，每个元素对应一条问题：
{"n": 序号, "order": "事实在前" | "理由在前" | "不适用", "keep": true 或 false, "why": "一句话，说明依据"}"""


def parse_rows(review_text: str) -> list[list[str]]:
    """把审稿表格解析成行；每行 6 列：等级 层 位置 原句 规则 建议。"""
    rows = []
    for line in review_text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and cells[0].lower() in LEVELS:
            rows.append([cells[0].lower()] + cells[1:6])
    return rows


def render_rows(rows: list[list[str]]) -> str:
    out = ["| 等级 | 层 | 位置 | 原句（前 40 字） | 违反的规则 | 建议改法 |", "|---|---|---|---|---|---|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def count_levels(rows: list[list[str]]) -> dict[str, int]:
    counts = {k: 0 for k in LEVELS}
    for r in rows:
        counts[r[0]] += 1
    return counts


def verify(scene: str, draft: str, rows: list[list[str]]) -> tuple[list[list[str]], list[tuple[list[str], str]], str]:
    """复核：让模型逐条判断初审意见是否成立。返回 (保留的行, [(剔除的行, 理由)], 备注)。
    复核失败时保留全部初审意见，不吞掉问题。"""
    if not rows:
        return rows, [], ""
    system = build_system_prompt(scene).split("## 输出格式")[0] + "\n\n" + VERIFY_ROLE
    items = "\n".join(
        f"{i}. [{r[0]}] 位置：{r[2]} | 原句：{r[3]} | 违反：{r[4]} | 建议：{r[5]}" for i, r in enumerate(rows, 1)
    )
    user = f"## 稿件\n\n{draft}\n\n## 待复核的问题\n\n{items}"
    try:
        raw = call_model(system, user, thinking=VERIFY_THINKING, json_out=True)
        verdicts = {int(v["n"]): v for v in json.loads(raw)}
    except Exception as exc:  # noqa: BLE001
        return rows, [], f"复核失败，已保留全部初审意见：{str(exc)[:120]}"
    kept, dropped = [], []
    for i, r in enumerate(rows, 1):
        v = verdicts.get(i)
        if v is not None and v.get("keep") is False:
            dropped.append((r, str(v.get("why", ""))))
        else:
            kept.append(r)
    return kept, dropped, ""


def review_text(scene: str, draft: str, do_verify: bool = True) -> dict:
    """对一段文本做初审（可选复核）。返回含初审行、保留行、剔除行、耗时的字典。"""
    truncated = len(draft) > MAX_DRAFT_CHARS
    if truncated:
        draft = draft[:MAX_DRAFT_CHARS]
    t0 = time.time()
    first = call_model(build_system_prompt(scene), draft)
    raw_rows = parse_rows(first)
    kept, dropped, note = (verify(scene, draft, raw_rows) if do_verify else (raw_rows, [], ""))
    return {"first_text": first, "raw_rows": raw_rows, "kept_rows": kept, "dropped": dropped,
            "note": note, "truncated": truncated, "elapsed": time.time() - t0}


def render_review(res: dict) -> str:
    kept, dropped = res["kept_rows"], res["dropped"]
    if not res["raw_rows"] and "PASS" in res["first_text"].upper():
        body = "PASS"
    elif not kept:
        body = "PASS（初审提出的问题经复核全部不成立）"
    else:
        body = render_rows(kept)
    if dropped:
        body += "\n\n复核剔除 %d 条：\n" % len(dropped)
        body += "\n".join(f"- [{r[0]}] {r[2]}：{r[3][:30]}… —— {why}" for r, why in dropped)
    if res["note"]:
        body += "\n\n" + res["note"]
    if res["truncated"]:
        body += f"\n\n（稿件超过 {MAX_DRAFT_CHARS} 字符，只审了前 {MAX_DRAFT_CHARS} 字符。）"
    return body


def review(scene: str, draft_path: Path, do_verify: bool = True) -> tuple[str, dict[str, int], float, dict]:
    """返回 (审阅意见, 各等级条数, 耗时秒, 原始结果)。"""
    res = review_text(scene, draft_path.read_text(encoding="utf-8"), do_verify)
    return render_review(res), count_levels(res["kept_rows"]), res["elapsed"], res
