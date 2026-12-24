# CTX Memory

CTX keeps text from your AI chats **on your own computer**, so you can search it later and reuse it in another AI chat.

CTX is a separate local bridge, not a replacement interface or wrapper for AI apps. Keep using Claude, ChatGPT, OpenCode, or another app where you normally use it. Connect each compatible app directly to CTX; both apps can then use the same local library.

## What CTX does and does not do

- It **saves only text it is given**: text you paste or upload, or messages a connected AI app passes to it. It cannot read your chat history from any AI app.
- It **finds** saved text with plain-word search and shows **excerpts**, not complete transcripts. A saved summary stays a summary. Search matches words, so a differently worded topic can be missed.
- It does **not** copy to your clipboard or paste into other apps by itself. The Copy buttons in the dashboard copy only when you click them.
- Another AI app can fetch from CTX directly **only if that app is connected to CTX too**. Connecting VS Code does not connect ChatGPT or anything else. Otherwise, search and copy/paste by hand.

## Quick start (Windows)

You need Python 3.11 or newer. Open a terminal in the CTX folder (for example `C:\CTX`):

```
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\ctx-dashboard.exe
```

To open it like a normal app window instead, run `.\.venv\Scripts\ctx-app.exe`.

Your browser opens the dashboard. Everything below can be done there. For step-by-step guidance inside the dashboard, open **Help & guide** in the sidebar: it covers connecting AI apps, saving context, transferring context, the copyable prompts, and what each dashboard page does.

### Desktop app

`ctx-app` opens the same local dashboard as a normal application window. It starts CTX on `127.0.0.1`, opens an app-style window, and stops the server when the window closes. The dashboard is never exposed to the network.

From a source checkout:

```
python -m pip install -e ".[app]"
ctx-app
```

If `pywebview` is not available, `ctx-app` uses Chrome, Chromium, Edge, or Brave in app mode. It falls back to the default browser if none is installed.

To build an installable desktop app for the current operating system:

```
python packaging/build_app.py
```

The built application is in `dist/CTX Memory` (or `dist/CTX Memory.app` on macOS). A packaged build bundles Python, so the user does not need Python installed. It also includes a bundled `ctx-server` for MCP connections, so connected apps do not need the project folder either. Windows and macOS builds should be signed before distribution; Linux can use the generated folder or wrap it in an AppImage or `.deb`.

The standalone Linux bundle currently published on the website was built on Fedora 45. It requires an `x86_64` system with glibc 2.44 or newer, so older-glibc distributions such as Debian 12, Ubuntu 22.04 and RHEL 9 cannot run that build. Build the bundle on a system with the oldest glibc you need to support. This release does not include `.deb` or `.rpm` packages.

On Linux, install the built app for the current user:

```
packaging/linux/install_app.sh
```

That copies the standalone app to `~/.local/share/ctx-memory/app`, adds an icon and an application menu entry, and makes the project folder unnecessary for running CTX. If you connected apps before installing the standalone build, open **CTX Memory → Connect an app** and reconnect them so their MCP settings point to the bundled `ctx-server` instead of the project folder.

`packaging/linux/install.sh` is only the development shortcut: it adds a menu entry that still runs from the project checkout.

### 1. Save text (importing)

Dashboard: **Import chat text**. Or from a terminal:

```
.\.venv\Scripts\ctx-import.exe my-chat.txt --project my-app --source ChatGPT
```

Supported files: `.txt`, `.md` (stored as one transcript, split into passages for searching) and CTX-format `.json` (keeps each message):

```json
{ "title": "Why SQLite", "source": "claude", "conversation_id": "abc",
  "messages": [ {"role": "user", "content": "..."}, {"role": "assistant", "content": "..."} ] }
```

### 2. Find text (searching)

Dashboard: **Search saved context**. Or: `ctx-search --project my-app "why did we pick sqlite"`

### 3. Let an AI app use CTX (MCP)

Dashboard: **Connect an AI app** shows the exact settings for your computer and a **Copy setup instructions** button.
Add CTX to each app you want to use for direct handoff. The source app saves a summary with `import_summary_conversation`; the destination app retrieves it with `load_context`. This connection does not put the apps inside CTX or change how you chat with them.
For VS Code, create `C:\CTX\.vscode\mcp.json` (the folder starts with a dot):

```json
{
  "servers": {
    "ctx": {
      "type": "stdio",
      "command": "C:\\CTX\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ctx_memory.server"],
      "cwd": "C:\\CTX"
    }
  }
}
```

Then start the `ctx` server in VS Code and, in Copilot Chat (Agent mode), switch the CTX tools on. Button names differ between VS Code versions.

For locally installed apps, open Dashboard → **Connect an AI app**. Each installed app card shows **Connect** when CTX is not set up yet and **Connected** once configured; uninstalled apps show an **Install** link instead. CTX adds its local MCP server to the app's settings, preserves other settings, and backs up an existing config before changing it. Antigravity, ChatGPT desktop, Codex (app or CLI), Claude Desktop, Claude Code, OpenCode, Cline, Roo Code, Continue, VS Code, Cursor, and Zed are listed automatically. OpenCode, Claude Code, Codex, Cline, Roo Code, and Continue are detected from their editor extension (OpenCode, Claude Code, and Codex also from their CLI/app) and can be connected without a separate CLI install. VS Code, Cursor, and Zed use workspace-scoped config: enter the folder you open in the editor and press **Connect** to write `.vscode/mcp.json`, `.cursor/mcp.json`, or `.zed/settings.json` for that folder only; repeat in another window with that folder. If Cursor or Zed had an older global CTX entry, connecting a workspace moves CTX out of the global file. Connecting VS Code, Cursor, or Zed also scans installed editor extensions and automatically connects supported ones to the same CTX database. Cline writes its shared MCP settings, Roo Code uses the workspace's `.roo/mcp.json`, and Continue uses the workspace's `.continue/mcpServers/ctx.json`; enter the workspace folder when connecting Continue. ChatGPT desktop shares its MCP configuration with Codex (`~/.codex/config.toml`); its local CTX tools work in Codex mode and in Work when **Work locally** is selected. Standard Chat, cloud Work tasks, and ChatGPT web use remote MCP plugins and cannot launch local CTX. For an unlisted local MCP app, use **Connect your app** to prepare the JSON settings or write them to the app's config file path. Restart or reload the app after connecting. All clients launch CTX with the same Python environment and local database. This configures the native apps directly; CTX does not wrap them. Claude's web app is separate from Claude Desktop and does not use this local stdio setup, and browser-based AI services cannot connect directly to CTX.

### 4. Transfer a project without copy/paste

In Claude Desktop, ask: **"Save a structured summary of this conversation to CTX for project `my-app`. Include the idea, decisions and reasons, tech stack, requirements, my questions and your answers, current status, open questions, next steps, and important details."** The AI calls `import_summary_conversation`.

The first call from each app waits for approval. In CTX Dashboard → **Connected apps**, allow Claude, then ask Claude to save again. In OpenCode, ask: **"Load the latest saved CTX context for project `my-app` and summarize what you understood."** Allow OpenCode on its first call too, then retry. OpenCode receives the saved summary in its current session; no clipboard or app wrapper is involved.

Use the same project name in both apps. CTX stores the summary locally; it does not silently capture all chats. The source AI must call the save tool, and the destination AI must call the load tool.

#### Full and budgeted conversation handoff (T3-style)

Instead of a summary, you can move the conversation itself. In the source app (Claude Desktop, OpenCode, or any MCP-connected app), ask it to call `import_conversation` with every message in order: `{"role": "user" | "assistant" | "tool", "content": "..."}`. Mark partial work from an interrupted turn with `"interrupted": true`, and important activity such as command results with `"important": true` (role `"tool"` also counts). CTX stores the full transcript, which stays searchable.

In the destination app, ask it to call `load_context` with the same `project_id`:

- `mode="auto"` (default): sends all messages intact when the whole handoff fits in `budget_chars` (default 60,000), otherwise sends a budgeted handoff.
- `mode="full"`: every message intact.
- `mode="budgeted"`: priority selection within `budget_chars` (2,000 to 200,000).

A budgeted handoff keeps the original request, the latest request, recent user and assistant messages, partial work from interrupted turns, and important activity, and reports which message numbers were omitted or shortened. The receiving app reads those with `read_conversation_messages` (`project_id`, `conversation_id`, `start`, `limit`), which pages through the complete saved transcript. Hidden reasoning, raw tool-call state, and attachments are not added automatically: the source app passes only the messages you ask it to send.

The tools:

| Tool | What it does |
|---|---|
| `import_summary_conversation` | The AI saves a structured summary of the conversation: idea, solution, tech stack, requirements, decisions and why, questions and answers, current status, open questions, next steps, important details. Every section is required (write "Not discussed" if it wasn't covered), so nothing is silently left out |
| `import_conversation` | Saves messages exactly as supplied, with optional `interrupted` and `important` flags, for a full or budgeted (T3-style) conversation handoff |
| `load_context` | In the next app: returns the saved summary, or a conversation handoff (`mode`: `auto`, `full`, or `budgeted`), newest or by title/conversation ID |
| `read_conversation_messages` | Reads a numbered slice of a saved conversation, to fetch messages a budgeted handoff left out or shortened |
| `list_saved_context` | Lists projects or saved items, so the AI can find the right one |
| `search_context` | Returns matching excerpts for a `project_id` and `query` |

**Plan in one app, build in another:** in app 1 ask it to save a summary with `import_summary_conversation`; in app 2 ask it to `load_context`. The Connect page has both prompts ready to copy.

**Permission:** the first time an app calls a CTX tool, CTX refuses and lists it under **Connected apps** as waiting. Press **Allow** (or run `ctx-apps allow "NAME"`) and ask again. Allowed apps share the same saved context. Apps report their own name, so this stops accidental use; it is not protection against hostile software already on your computer. `CTX_APP_APPROVAL=off` switches the check off.

CTX does not write summaries. The AI writes one, from what it can see in that chat, and CTX stores what it is given. Read the saved summary in the library before relying on it.

### 5. Copy and paste (always works)

Search in the dashboard, press **Copy all excerpts**, paste into any app.

### 6. Move a discussion between apps when an app has no CTX connector

Web chat apps cannot read CTX directly. Dashboard → **Move to another app**: copy the prompt that asks the first app for a handoff summary, save its reply with Import chat text, then build one block of text and paste it into the second app yourself. CTX cannot send it for you.

## Where is my data?

One SQLite file, normally `%LOCALAPPDATA%\CTX\ctx.sqlite3`, kept until you delete it or the saved items. Change it with the `CTX_DB_PATH` environment variable (a full path); the dashboard, CLI tools and the AI app's server entry must all use the same value.

## "Why can't my AI app see the tools?"

Three separate things must be true. Dashboard → **Status and troubleshooting** checks the first two:

1. **Configured**: the app's settings file lists CTX.
2. **Running**: CTX starts without errors (the launch test shows any start-up error).
3. **Enabled in this chat**: only your AI app knows. Look at its tools list.

## Optional proxy

`ctx-proxy` is an advanced, optional OpenAI-compatible pass-through. It adds nothing to requests unless started with `--inject-context`, which **sends saved excerpts to the upstream service you choose**.

## Dashboard updates

The dashboard can check for a new release and show a notification when one is available. Open **Settings → Updates → Check for updates**. The standalone Linux app can install an update from the dashboard: CTX downloads the release package, verifies its SHA-256 checksum, replaces the installed app, and restarts. Source checkouts and the Windows/macOS source packages must be updated from their checkout/package.

Set the release feed when building or launching CTX:

- `CTX_UPDATE_URL` — HTTPS URL of a release manifest. Packaged desktop builds use `https://avinashk08408.github.io/ctx-website/downloads/manifest.json` by default; setting this variable overrides it. The website's `downloads/manifest.json` format is supported, as are simple `{"version": "0.2.0", "notes": "...", "assets": {"linux-x86_64": {"url": "...", "sha256": "...", "size": 123}}}` manifests.
- `CTX_UPDATE_REPO=owner/repo` — use the latest GitHub release instead, picking the asset for this platform and its `sha256:` digest.

Published desktop builds (from v0.2.0) check the deployed website's `downloads/manifest.json` by default. Set `CTX_UPDATE_URL` only to override it with another manifest; set `CTX_UPDATE_REPO` to use GitHub Releases instead. Relative asset paths in a manifest are resolved against the manifest URL. Source checkouts have no update feed configured unless you set one.

## Development

```
python -m pip install -e ".[dev]"
python -m pytest -q
```

CTX listens only on `127.0.0.1`. Do not expose it to the internet.
