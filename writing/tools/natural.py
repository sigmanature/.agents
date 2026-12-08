#!/usr/bin/env python3
"""natural.py -- 语感审阅：不引用规则，按句、段、全文三级读。

规则层回答“违反了哪条规范”，语感层回答“哪里需要回读、哪里不像人话、
哪一段没有由头、全文结构是否成立”。三层分开提问，避免模型滑回逐句找错。

语感层积累的对照对（EXAMPLES.tsv 里 rule 以 EAR 开头的行）只用于类比，
不升级成规则；同一类卡点反复出现三次以上，才考虑提炼成 U 系列规则。
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import review as rv

WRITING_DIR = Path(__file__).resolve().parent.parent
EXAMPLES_FILE = WRITING_DIR / "EXAMPLES.tsv"

REGISTER = """判断对象是“正式的书面技术中文”，不是口语化程度。书面语本身不是卡点，不要把正式表达改写成口语。"""

SENTENCE = f"""你是中文技术写作的母语编辑。你不引用规则，只凭读感判断。

{REGISTER}

只报三类：
1. 需要回读一次才能确定意思：承接缺失、指代不清、主语跳跃、逻辑跳步。
2. 可能被误解的句子。
3. 明显生硬到影响阅读：名词堆叠、动宾残缺、修饰语套娃。

不要报：同义替换、语气更口语、加“我们/大家”、把长句拆短但信息不变。
如果改写只是让句子更口语或更短，而原句读一遍就懂，不要报。

对每个卡点：
- 卡点类型：承接 / 指代 / 主语 / 逻辑 / 生硬；
- 人话版：保持事实与书面语体，改成一遍能读懂的句子；
- 严重度：blocker = 会误解；major = 必须回读；minor = 明显不顺但不影响理解。

不要引用规则编号。最多 10 条。
输出一张 Markdown 表格：| 严重度 | 位置 | 原句（前 40 字） | 卡点类型 | 人话版 |
没有问题就只输出 PASS。
"""

PARAGRAPH = f"""你是中文技术写作的母语编辑。这一遍只看段落结构，不改写句子。

{REGISTER}

对每一段（按 ## 或 ### 标题、空行切分），回答四个问题，即使句子本身通顺也要报：
1. 由头：前两句里有没有交代这件事从哪来——在哪个项目、测试、评审中发现，或为了解决什么？纯机制定义不算由头；整段都没有才报“由头缺失”。
2. 链条：从第二句起，每句是否承接上一句（因果、转折、递进、举例）？把中间任意一句删掉，链条会不会断？断了报“因果链断裂”。
3. 话题：这一段是否只讲一件事？中途换话题没有过渡，报“话题跳跃”。
4. 角色歧义：只有角色句会让读者误解某项工作由谁完成（把他人成果读成作者的，或把作者的工作读成他人的）时才报“角色歧义”；角色句放在段首或段尾、只是范围声明，不报。

对每个卡点：
- 严重度：blocker = 读者看不懂这段在讲什么；major = 需要回读才能拼出逻辑；minor = 结构松但能懂；
- 重排建议：只给骨架（先说什么、再说什么、角色句放哪），不要逐句改写。

不要引用规则编号。最多 12 条。
输出表格：| 严重度 | 位置 | 段落首句（前 40 字） | 卡点类型 | 重排建议 |
没有问题就只输出 PASS。
"""

DOC = f"""你是技术写作的结构编辑。这一遍不看句子细节，只看全文结构。

{REGISTER}

输入是每个条目的标题、第一句和最后一句。判断四件事：
1. 主线：条目顺序是否服务一条主线？有没有离题或孤立的条目？
2. 重复与口径：同一事实或数字是否在多条重复，且口径不一致？
3. 粒度：条目之间是否存在包含或重叠，应该合并、拆分或明确分工？
4. 术语与体裁：命名是否统一？有没有混入述职或 PPT 的元语言？

对每个问题：
- 严重度：blocker = 结构上读不出主线；major = 需要调整条目；minor = 命名或措辞不统一；
- 建议动作：合并 / 拆分 / 删除 / 补齐 / 统一命名，写清涉及哪几条。

不要引用规则编号。最多 10 条。
输出表格：| 严重度 | 类型 | 涉及条目 | 问题 | 建议动作 |
没有问题就只输出 PASS。
"""


def load_ear_examples() -> list[dict[str, str]]:
    if not EXAMPLES_FILE.exists():
        return []
    with EXAMPLES_FILE.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    return [r for r in rows if str(r.get("rule", "")).upper().startswith("EAR")]


def build_system(base: str) -> str:
    examples = load_ear_examples()
    if not examples:
        return base
    blocks = []
    for ex in examples:
        blocks.append(
            f"[{ex.get('id')}]\n"
            f"❌ {ex.get('before')}\n"
            f"为什么卡：{ex.get('why_bad')}\n"
            f"✅ {ex.get('after')}"
        )
    return base + "\n\n# 语感对照（按类比判断，不要套规则）\n\n" + "\n\n".join(blocks)


def build_outline(draft: str) -> str:
    """把全文压成“标题 + 每段首句 + 末句”，用于全文级审阅。"""
    lines = draft.splitlines()
    chunks: list[tuple[str, str]] = []
    title = ""
    cur: str | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        text = " ".join(x.strip() for x in buf if x.strip())
        sents = [s for s in re.split(r"(?<=[。！？])", text) if s.strip()]
        first = sents[0] if sents else ""
        last = sents[-1] if len(sents) > 1 else ""
        chunks.append((cur, f"第一句：{first}\n最后一句：{last}"))
        buf = []

    for line in lines:
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            flush()
            cur = line[3:].strip()
            continue
        if cur is not None:
            buf.append(line)
    flush()

    body = "\n\n".join(f"## {head}\n{body}" for head, body in chunks)
    return f"# {title}\n\n{body}"


def review(scene: str, path: Path, level: str = "all", thinking: int = 1024) -> str:
    draft = path.read_text(encoding="utf-8")
    parts: list[tuple[str, str]] = []
    if level in ("sentence", "all"):
        parts.append(("句级", rv.call_model(build_system(SENTENCE), draft, thinking=thinking)))
    if level in ("paragraph", "all"):
        parts.append(("段级", rv.call_model(build_system(PARAGRAPH), draft, thinking=thinking)))
    if level in ("doc", "all"):
        outline = build_outline(draft)
        parts.append(("全文级", rv.call_model(build_system(DOC), outline, thinking=thinking)))
    return "\n\n".join(f"### {name}\n{text}" for name, text in parts if text)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        sys.stderr.write("usage: natural.py <scene> <file.md> [sentence|paragraph|doc|all]\n")
        raise SystemExit(1)
    target = Path(sys.argv[2])
    if not target.exists():
        sys.stderr.write(f"Error: {target} does not exist.\n")
        raise SystemExit(1)
    lvl = sys.argv[3] if len(sys.argv) > 3 else "all"
    print(review(sys.argv[1], target, level=lvl))
