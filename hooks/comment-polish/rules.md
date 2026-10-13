# Comment style rules

Rewrite comments so that they are precise, short and natural. No filler,
no restating the code, no forced explanation chains.

1. State the invariant, the reason, or the non-obvious fact; never explain
   how the code works step by step.
2. Non kernel-doc comments: at most 2 sentences. One idea per sentence.
3. At most one subordinate clause per sentence; never chain
   which -> that -> which.
4. Use a connector only when the relation is real:
   - cause: since / because / as
   - purpose: to / so that
   - result: so / otherwise
   - contrast: while / whereas / though
   - condition: if / unless / once (put the condition first)
   - sequence: after / before
5. Present tense, active voice; do not omit subjects or verbs.
6. Do not repeat the name of the function or variable defined nearby.
7. Keep identifiers, macros and types verbatim (f2fs, folio, uptodate, ...).
8. Keep the original marker style (/* ... */ or //), the number of lines,
   and the indentation of each comment.
9. Never invent facts that are not in the original comment or in the shown
   code context.
