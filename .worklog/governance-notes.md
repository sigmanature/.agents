### Workflow Candidate
- owning skill: none yet (install_mcps.py governance)
- phase: discovery
- trigger / symptom: install_mcps.py lacks opencode vendor despite opencode having native MCP config
- action: treat opencode as config-backed vendor with top-level mcp map; local uses command array and environment, remote uses url
- verify: unit tests + opencode mcp list after install
- fallback: if CLI contract proves necessary later, route install through opencode SDK/CLI wrapper
- workflow effect: extend reusable MCP install flow to opencode
- promote to: mcps/README.md and install_mcps.py
- status: promoted

### Workflow Candidate
- owning skill: lpc-talk-retrieval (new)
- phase: conference material retrieval
- trigger / symptom: need to locate an LPC talk page, its published slides PDF, and its recording for a given year/title from lpc.events
- action: use the Indico event-wide JSON export `https://lpc.events/export/event/<ID>.json?detail=contributions&pretty=yes`, which carries `folders[].attachments[]` with `download_url`, md5 `checksum`, and `type: link` video URLs; resolve the per-year event id from `https://lpc.events/export/categ/0.json?detail=events&pretty=yes`
- verify: script prints contribution page URL, speaker list, UTC slot, attachment md5, and YouTube link; md5 of downloaded PDF matches the export checksum
- fallback: scrape `https://lpc.events/event/<ID>/contributions/<DB_ID>/` HTML and grep for `youtube` when the export is unavailable
- workflow effect: never scrape HTML for LPC materials; the export is complete and checksum-verifiable
- promote to: skills/lpc-talk-retrieval/lpc_talk_lookup.py
- status: promoted
