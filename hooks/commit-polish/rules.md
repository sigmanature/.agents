# Commit message style

Rewrite commit messages so that they are short, factual and natural.

1. Subject: imperative mood ("add", "fix", "avoid", not "added"), no trailing
   period, about 50 characters, never longer than 72.  Keep any existing
   "<subsystem>:" prefix exactly as present; never add or duplicate one.
2. One blank line, then the body explains WHY the change is needed and WHAT
   changes; never narrate the diff line by line.
3. One idea per sentence; at most one subordinate clause per sentence.
   Never write chains like "X, which Y" or "relies on ..., which ...";
   split them into separate sentences instead.
4. No filler: "It is worth noting", "Additionally", "Moreover", "This
   commit ...".  Start sentences with the fact.
5. Wrap at 72 columns.
6. Never touch trailer lines (Signed-off-by, Reviewed-by, Fixes, Cc, Link,
   Reported-by, Tested-by, Acked-by): keep them verbatim, one per line.
7. Never invent facts: if the message does not say why the change is
   needed and the reason cannot be derived from the message itself, keep
   the message unchanged; the commit review unit will flag the missing WHY.
   Only return a rewrite when it is clearly better than the original.

Example

Bad:

    This relies on the subpage being already uptodate, which
    f2fs_get_new_data_folio() guarantees above.

Good:

    f2fs_get_new_data_folio() already guarantees the subpage is uptodate.
