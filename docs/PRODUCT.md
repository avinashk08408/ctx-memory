# CTX Memory: product notes

## Current product
A local-first tool that stores text from AI chats in one SQLite file, searches it with FTS5, and exposes two MCP tools (`import_conversation`, `search_context`) over stdio. Companion CLIs: `ctx-import`, `ctx-search`, `ctx-dashboard`, `ctx-connect`, optional `ctx-proxy`.

## Usability gaps this build addresses
1. Setup needed hand-written JSON and terminal knowledge -> Connect page generates it with the user's real paths and a copy button.
2. "Configured", "running" and "tools enabled in this chat" were confused -> shown as three separate checks; CTX tests the first two and says it cannot see the third.
3. Saving was invisible -> every import reports title, project, source, counts and database path; failures say "Not saved".
4. Search results looked like transcripts -> labeled "historical excerpt", with a note that they are incomplete.
5. Reuse in other apps was unclear -> the UI states that the destination app must connect to CTX, otherwise copy/paste.

## User journey
Install -> `ctx-dashboard` -> Start page checklist -> Import chat text (or connected app calls `import_conversation`) -> Search saved context -> reuse: connected app calls `search_context` (result lands in that chat), or **Copy all excerpts** and paste.

## Navigation
Start here - Import chat text - Search saved context - Saved library - Connect an AI app - Status and troubleshooting - Advanced settings (database path, proxy).

## Architecture
- `paths`, `db` (SQLite + FTS5), `service` (validation; the only layer the other parts call), `importer`, `search_cli`, `server` (FastMCP/stdio), `connect` (setup text, config check, launch test), `dashboard` (stdlib HTTP server + static HTML/CSS/vanilla JS), `proxy`, `netguard`.
- Dashboard security: loopback-only bind, Host-header check, Origin check on writes, JSON-only POSTs, 8 MB body cap, CSP, no `innerHTML`.

## Behaviour choices
- Same project + source + conversation ID replaces the earlier copy. Blank ID = fingerprint of the content, so importing identical text twice replaces rather than duplicates.
- Project names are lower-cased and trimmed.
- Plain text is split into ~2,000-character passages at line breaks so excerpts are focused; joining them restores the text exactly (line endings normalised to `\n`).
- Search: all words must match (word prefixes allowed); if nothing matches, falls back to any word and says so. Titles are searchable.

## Not built (proposed)
Semantic (meaning-based) search; import of chat-export formats from specific apps; a "temporary / in-memory" mode; automatic summarising.

## Added: plan in one app, continue in another
- `import_summary_conversation` (10 required sections), `load_context`, `list_saved_context`; schema version 2 adds an `apps` table.
- Per-app permission: unknown apps are refused and listed as waiting; Connected apps page and `ctx-apps` CLI change status. Names are self-reported by the MCP client.
- Summaries are written by the calling AI; CTX enforces that every section is present but cannot verify accuracy.
- Claude Desktop and OpenCode can be configured directly from the Connect page. Their user-level MCP settings launch CTX with the same interpreter/database; existing app settings are merged and backed up before writing. They remain native apps; CTX does not host or wrap their chat UI.

## Added: T3-style full and budgeted conversation handoff
- `import_conversation` stores the full message history; each message may carry optional `interrupted` and `important` flags (schema version 3 adds these columns to `messages`; older databases are migrated in place).
- `load_context` accepts `mode` (`auto`, `full`, `budgeted`) and `budget_chars` (default 60,000). For `auto`, short conversations come through intact; long ones get a budgeted selection prioritizing the first and latest user requests, recent user/assistant messages, interrupted partial work, and important activity such as tool results. Omitted and shortened messages are listed in the response.
- `read_conversation_messages` pages through the complete saved transcript by 1-based message number, so the receiving app can fetch anything the budgeted handoff left out. The full transcript remains searchable.
- App prompts on the Connect and Move pages cover the full-conversation save/load flow for Claude Desktop, OpenCode, and any other MCP-connected app.
- Honest limit: the source AI supplies the messages; hidden reasoning, raw tool-call state, and attachments are not transferred unless included as message text.
