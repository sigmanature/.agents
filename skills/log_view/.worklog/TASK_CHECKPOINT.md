# Log Registry v2 — Task Checkpoint

| Parameter | Value | Domain | Self-Check | Owner Script | Status |
|---|---|---|---|---|---|
| User-visible file types | `log`, `result`, `document`, `config` only | classifier/UI | Classifier unit tests and Playwright type-filter assertions; no `artifact` option is rendered | `tests/test_classifier.py` | ok |
| Storage backend | SQLite 3 with WAL | backend | `PRAGMA journal_mode` returns `wal`; concurrent upsert test passes | `tests/test_registry_store.py` | ok |
| Test watch interval | 0.20 seconds | watcher | Watcher integration test observes a generated file and API revision advances before timeout | `tests/test_watcher.py` | ok |
| Browser cache revision protocol | revision delta + IndexedDB | frontend/API | Playwright reload sees only generated delta and newly created rows | `tests/ui/incremental.spec.js` | ok |
| Recent-files limit | 300 entries | frontend | Playwright opens 301 files; newest is first and oldest is evicted | `tests/ui/recent.spec.js` | ok |
| OpenCode model | `Internal-DS/deepseek/deepseek-v4-flash` | external fixture generation | OpenCode transcript and fixture manifest show model run and at least 100 generated files | `tests/e2e/generate_opencode_fixture.sh` | ok |
| Playwright browser | `/usr/bin/google-chrome` | browser validation | Playwright config launches Chrome and writes screenshots | `tests/ui/playwright.config.js` | ok |
| Test workspace | isolated temporary workspace under `.worklog/acceptance/` | integration | Test report records workspace path and it contains only generated fixture data | `tests/ui/helpers.js` | ok |

## Constraints

- User-visible filtering remains intentionally simple: only file type, search, existing category filter, and the existing views plus Recent.
- `artifact`, `role`, and `domain` are not user-visible concepts and must not be added.
- Existing CSV/TSV preview, flat/grouped/experiment views, search, pagination, and dark visual style are regression-tested.
