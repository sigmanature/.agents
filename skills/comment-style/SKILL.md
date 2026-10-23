---
name: comment-style
description: Write or refine code comments (especially Linux kernel / f2fs patches) so they are short, factual and natural. Use when adding comments to code, rewording review comments, or when the user says a comment is verbose, repetitive, or hard to read.
---

# Comment style

Write comments that state the invariant, the reason, or the non-obvious fact.
Nothing else. The goal is a comment a reviewer reads once and trusts.

## Hard rules

1. Non kernel-doc comments: at most 2 sentences, one idea per sentence.
2. Say WHAT / WHY, never HOW the code works step by step
   (`Documentation/process/coding-style.rst`, "Commenting": "NEVER try to
   explain HOW your code works in a comment").
3. Do not repeat the function or variable defined below the comment.
4. Present tense, active voice; keep subjects and verbs explicit.
5. At most one subordinate clause per sentence; never chain
   which -> that -> which.
6. Keep identifiers, macros and types verbatim (f2fs, folio, uptodate, ...).
7. No opener filler: "It is worth noting", "Note that", "The reason is that",
   "this means that". Delete them and start with the fact.
8. No "in order to" (use "to"); no "due to the fact that" (use "since").
9. Prefer a comment at a declaration or call site over one inside a function
   body; keep inline comments to one or two lines.
10. Never invent facts. If the invariant is unknown, ask instead of guessing.

## Connectors (use only when the relation is real)

| relation | connectors | example |
|---|---|---|
| cause | since / because / as | The lookup is safe because callers hold the folio lock. |
| purpose | to / so that | Take a bias to keep writeback alive. |
| result | so / otherwise | The block is freed by truncate, so re-reads return zeros. |
| contrast | while / whereas / though | Small folios take the shortcut, while large ones must wait. |
| condition | if / unless / once (condition first) | If the folio is not uptodate, read the missing subpages first. |
| sequence | after / before | Drop the flag after the last dirty subpage is written back. |

## Forbidden patterns (observed failures)

- Chained reference: "X relies on Y, which Z guarantees" -> name the guarantee
  directly: "Y is guaranteed by Z."
- Restating state the code already shows (function name, parameters, the if).
- Explaining the obvious as a second sentence when the first already covers it.
- Three or more clauses in one sentence.
- Generic hedging ("probably", "should be") when the code has a definite rule.

## Examples

Bad (two chained clauses plus filler):

```
/*
 * This relies on the subpage being already uptodate, which
 * f2fs_get_new_data_folio() guarantees above, and it is worth
 * noting that dirty data must always be valid.
 */
```

Good:

```
/*
 * The subpage is already uptodate because f2fs_get_new_data_folio()
 * guarantees it. Dirty data must remain valid.
 */
```

Bad (internal signal explained twice):

```
/*
 * A WB_SYNC_ALL writeback is in progress, so defer this writeback.
 * -EBUSY is an internal signal for writeback_iter() to stop iterating;
 * it is cleared to 0 before returning to the caller.
 */
```

Good:

```
/*
 * A WB_SYNC_ALL writeback is in progress, so defer this writeback.
 * Mark the error as -EBUSY to let writeback_iter() stop iterating.
 */
```

## Workflow

1. Draft the comment with the hard rules above.
2. Self-check: sentence count? connector justified? any filler? anything the
   code already says?
3. Optional second pass through the comment-polish helper (same rules as the
   hot hook):

   ```bash
   printf '%s' "<snippet>" | python3 /home/nzzhao/.agents/hooks/code-review-hook/packs/comment-polish/polish.py
   ```

4. New comments added through the edit/write tools are rewritten
   automatically by the comment-polish hot hook
   (`tool.execute.before`, rules in
   `/home/nzzhao/.agents/hooks/code-review-hook/packs/comment-polish/rules.md`).
   Bash heredoc/sed edits bypass the hook: write comments through the
   edit/write tools.

## References

- `Documentation/process/coding-style.rst` (Commenting)
- `Documentation/doc-guide/kernel-doc.rst`
- Google developer documentation style guide: Sentence structure; API reference
  code comments (present tense, do not repeat names, short first sentence)
- ASD-STE100 Simplified Technical English: short sentences, active voice,
  simple tenses, one idea per sentence
