# 场景：code-comment（代码注释 / 补丁注释规范）

在 `~/.agents/writing/STANDARD.md` 母本规范之上，本场景叠加以下特化增量约束。通用母本规则不再重复。

---

## C1. 只说“是什么（WHAT）”和“为什么（WHY）”，不说“代码怎么运行（HOW）”

- 遵循 Linux 内核规范（`Documentation/process/coding-style.rst`）：代码本身已经表达了步骤，注释只记录不变式、硬件边界或不明显的因果缘由。
- ❌ 逐行复述代码：“遍历链表，如果是空指针则跳出循环并释放锁……”
- ✅ 声明不变式：“持有 folio 锁时调用该查找是安全的；脏数据在回写期间必须保持有效。”

---

## C2. 长度与结构约束

- 非 kernel-doc 注释：最多 2 句话，一句话表达一个核心观点；
- 严禁连续嵌套从句（严禁链式 `which -> that -> which`）；
- 使用一般现在时、主动语态，主谓语明确；
- 单行内联注释尽量保持在 1~2 行之内，优先写在函数入口声明或调用点处，而非深层循环内部。

---

## C3. 严禁废话填充词（Filler Removal）

删除毫无信息量的开头虚词，直接以事实起句：
- ❌ 剔除："It is worth noting that...", "Note that...", "The reason is that...", "In order to..."
- ✅ 直接起句："Since...", "To keep writeback alive, ...", "Mark the error as -EBUSY to..."

---

## C4. 英文注释不用冒号拼接分句

- 冒号只用于引出列表、示例、kernel-doc 的 `@参数:` 或格式标签；不要用它把两个独立的陈述句接成一句。
- 冒号后的分句会被读成前一句的补充说明，但它往往是独立的下一步动作或结论，容易让读者把因果归错。
- ❌ “The multi-page slot may have been released.  @index is then a single-page slot: lock it and read its size again.”
- ✅ “The multi-page slot may have been released.  @index is then a single-page slot.  Lock it and read its size again.”

---

## C5. 严禁使用分号（;）拼接分句

- 英文注释里严禁使用分号拼接两个独立陈述句或动宾分句。
- 分号会把两个完整独立的动作（如提示性检查与后续处理）粘连为拖沓长句；直接用句号断开，独立陈述。
- ❌ “Check the slot's multi-page flag without lock as a hint; callers will recheck while holding the head slot lock.”
- ✅ “Check the slot's multi-page flag without lock as a hint. Callers will recheck while holding the head slot lock.”
