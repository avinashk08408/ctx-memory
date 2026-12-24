"use strict";
/* CTX Memory dashboard. Plain JavaScript. Saved text is only ever inserted with textContent. */

const view = document.getElementById("view");
const announceBox = document.getElementById("announce");

/* ---------- small helpers ---------- */
function el(tag, props, ...kids) {
  const node = document.createElement(tag);
  for (const [key, val] of Object.entries(props || {})) {
    if (val === null || val === undefined || val === false) continue;
    if (key === "class") node.className = val;
    else if (key === "text") node.textContent = val;
    else if (key === "value") node.value = val;
    else if (key.startsWith("on") && typeof val === "function") node.addEventListener(key.slice(2), val);
    else node.setAttribute(key, val === true ? "" : String(val));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

function announce(message) {
  announceBox.textContent = "";
  window.setTimeout(() => { announceBox.textContent = message; }, 30);
}

async function api(path, options) {
  const opts = options || {};
  let res;
  try {
    res = await fetch(path, {
      method: opts.method || "GET",
      headers: opts.body ? { "Content-Type": "application/json" } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
  } catch (err) {
    throw new Error("CTX could not reach the dashboard. Check that the CTX app or dashboard window is still open.");
  }
  let data = null;
  try { data = await res.json(); } catch (err) { /* handled below */ }
  if (!res.ok || !data || data.ok === false) {
    const error = new Error((data && data.error) || "The dashboard answered with an error (" + res.status + ").");
    error.status = res.status;
    throw error;
  }
  return data;
}

function notice(kind, title, ...body) {
  const role = kind === "error" ? "alert" : "status";
  return el("div", { class: "notice notice-" + kind, role }, title ? el("h3", { text: title }) : null, body);
}

function fmtDate(iso) {
  const d = new Date(iso);
  return isNaN(d) ? String(iso) : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
function timeAgo(iso) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return "just now";
  if (seconds < 3600) return Math.floor(seconds / 60) + " min ago";
  if (seconds < 86400) return Math.floor(seconds / 3600) + " hr ago";
  return Math.floor(seconds / 86400) + " days ago";
}
function fmtBytes(n) {
  if (n < 1024) return n + " bytes";
  if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
}
function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }

function remember(key, value) { try { localStorage.setItem("ctx." + key, value); } catch (e) { /* optional */ } }
function recall(key) { try { return localStorage.getItem("ctx." + key) || ""; } catch (e) { return ""; } }

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = el("textarea", { "aria-hidden": "true", style: "position:fixed;left:-999px;top:0" });
  ta.value = text;
  document.body.append(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } finally { ta.remove(); }
  if (!ok) throw new Error("copy blocked");
}

/* A copy button that only says "Copied" after the browser confirms it. */
function copyButton(label, getText, quiet) {
  const status = el("span", { class: "small muted", "aria-hidden": "true" });
  const btn = el("button", { type: "button", class: quiet ? "quiet" : "", text: label, onclick: async () => {
    try {
      await copyText(getText());
      status.textContent = "Copied to your clipboard.";
      announce("Copied to your clipboard.");
    } catch (err) {
      status.textContent = "Your browser blocked copying. Select the text and copy it yourself.";
      announce("Copy failed.");
    }
    window.setTimeout(() => { status.textContent = ""; }, 5000);
  } });
  return el("span", { class: "row" }, btn, status);
}

async function withBusy(button, busyLabel, task) {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = busyLabel;
  try { return await task(); } finally { button.disabled = false; button.textContent = original; }
}

function codeBlock(text) { return el("pre", null, el("code", { text })); }

const SECTION_TITLES = {
  idea: "The idea or goal", solution_approach: "The solution or approach", tech_stack: "Tech stack",
  requirements_and_constraints: "Requirements and constraints", decisions_and_reasons: "Decisions and why",
  questions_and_answers: "Questions asked and the answers given", current_status: "Current status",
  open_questions: "Open questions", next_steps: "Next steps", important_details: "Important details (names, versions, numbers, code)",
};

function pageHead(eyebrow, title, lead) {
  return el("header", { class: "page-head" },
    eyebrow ? el("p", { class: "eyebrow", text: eyebrow }) : null,
    el("h1", { text: title, tabindex: "-1" }),
    lead ? el("p", { class: "lead", text: lead }) : null);
}

function sectionHead(title, note) {
  return el("div", { class: "section-head" }, el("h2", { text: title }), note ? el("p", { class: "section-note", text: note }) : null);
}

function promptBlock(label, text, copyLabel) {
  return el("div", { class: "prompt-block" },
    el("span", { class: "prompt-label", text: label }),
    el("pre", { text }),
    el("div", { class: "prompt-foot" }, copyButton(copyLabel, () => text, true)));
}

/* ---------- views ---------- */
const views = {};

views.home = async function () {
  const root = el("div");
  root.append(
    pageHead("Local context workspace", "CTX Memory", "Keep using each AI app in its own interface. CTX is a separate local bridge that saves context from one app and gives it to another."),
    el("div", { class: "home-actions" },
      el("a", { class: "btn", href: "#/import", text: "Save context" }),
      el("a", { class: "btn btn-secondary", href: "#/connect", text: "Connect an AI app" })),
    el("div", { class: "steps steps-two" },
      el("div", { class: "step" }, el("div", { class: "step-head" }, el("span", { class: "step-n", text: "1", "aria-hidden": "true" }), el("h3", { text: "Save" })),
        el("p", { text: "Ask a connected AI app to save a summary, or paste or upload chat text yourself. CTX saves only what it is given." }),
        el("a", { href: "#/import", text: "Import chat text" })),
      el("div", { class: "step" }, el("div", { class: "step-head" }, el("span", { class: "step-n", text: "2", "aria-hidden": "true" }), el("h3", { text: "Continue elsewhere" })),
        el("p", { text: "Use one short prompt to save this chat, then another in a connected app to load it." }),
        el("a", { href: "#/help", text: "Get save and load prompts" }))
    ),
    sectionHead("Your setup", "Live status of this CTX installation")
  );
  const holder = el("div", null, el("div", { class: "panel" }, el("p", { class: "muted", text: "Checking…" })));
  root.append(holder);
  try {
    const s = await api("/api/status");
    const t = s.totals;
    const items = [
      [s.database_ready ? "ok" : "bad", s.database_ready ? "Your saved text is stored on this computer." : "CTX cannot use its database.",
        s.database_ready ? s.database_path : s.database_error],
      [t.conversation_count ? "ok" : "wait", t.conversation_count ? "You have saved " + plural(t.conversation_count, "conversation") + " in " + plural(t.project_count, "project") + "." : "Nothing is saved yet.",
        t.conversation_count ? null : "Start with Import chat text."],
      [s.mcp_package_installed ? "ok" : "bad", s.mcp_package_installed ? "AI apps can connect to CTX." : "The connection package (mcp) is not installed.",
        s.mcp_package_installed ? null : "In the CTX folder run: python -m pip install -e ."],
    ];
    holder.replaceChildren(el("div", { class: "panel setup-panel" },
      el("ul", { class: "checklist" }, items.map(([state, text, extra]) =>
        el("li", null, el("span", { class: "dot dot-" + state, "aria-hidden": "true", text: state === "ok" ? "✓" : state === "bad" ? "!" : "" }),
          el("div", null, el("span", { class: "sr-only", text: state === "ok" ? "Done: " : state === "bad" ? "Problem: " : "To do: " }), text,
            extra ? el("div", { class: "small muted mono", text: extra }) : null)))),
      el("div", { class: "row" },
        el("a", { class: "btn", href: t.conversation_count ? "#/library" : "#/import", text: t.conversation_count ? "View saved items" : "Save your first chat" }),
        el("a", { href: "#/connect", text: "Connect an AI app" }))));
  } catch (err) {
    holder.replaceChildren(notice("error", "Could not check your setup", err.message));
  }
  root.append(el("section", { class: "panel privacy-panel" },
    el("div", { class: "section-head" }, el("h2", { text: "How your context is handled" }), el("span", { class: "badge badge-ok", text: "Local-first" })),
    el("p", { class: "muted", text: "CTX stores only text an AI app or you send to it. CTX does not read your chat history by itself, scan app history, or put text into your clipboard." }),
    el("ul", null,
      el("li", { text: "Each AI app needs its own CTX connection to load saved context directly." }),
      el("li", { text: "Connected apps can load saved context with CTX tools; open Saved items to inspect what is stored." }))));
  return root;
};

views.help = async function () {
  const root = el("div", null,
    pageHead("Guide", "Help & guide", "Connect AI apps to CTX, save context, move it to another app, and find your way around the dashboard."),
    notice("info", "The short version",
      el("p", { text: "Connect each app you want to use, save a summary or a full chat, then load it in another connected app. If an app cannot connect to CTX, copy the saved text and paste it into that app yourself." })),
    el("div", { class: "steps" },
      el("div", { class: "step" }, el("div", { class: "step-head" }, el("span", { class: "step-n", text: "1", "aria-hidden": "true" }), el("h3", { text: "Connect" })),
        el("p", { text: "Let an app on this computer start CTX and use its tools. You can also add the MCP settings manually." }),
        el("a", { href: "#/connect", text: "Connect an AI app" })),
      el("div", { class: "step" }, el("div", { class: "step-head" }, el("span", { class: "step-n", text: "2", "aria-hidden": "true" }), el("h3", { text: "Save" })),
        el("p", { text: "Paste or upload chat text in the dashboard, or ask a connected app to save a summary or the full conversation." }),
        el("a", { href: "#/import", text: "Save context" })),
      el("div", { class: "step" }, el("div", { class: "step-head" }, el("span", { class: "step-n", text: "3", "aria-hidden": "true" }), el("h3", { text: "Transfer" })),
        el("p", { text: "Load the saved context in another connected app, or build a handoff and paste it into any app yourself." }),
        el("a", { href: "#/transfer", text: "Share context" })))
  );

  const manualJson = JSON.stringify({
    mcpServers: {
      ctx: {
        command: "/path/to/ctx/.venv/bin/python",
        args: ["-m", "ctx_memory.server"]
      }
    }
  }, null, 2);

  root.append(
    sectionHead("Connect an AI app", "Use the dashboard, or add the MCP settings manually"),
    el("section", { class: "panel" },
      el("h3", { text: "Use the Connect page" }),
      el("ol", null,
        el("li", null, "Open ", el("a", { href: "#/connect", text: "Connect an app" }), ". CTX checks each supported app on this computer."),
        el("li", { text: "Installed and not set up yet: press Connect. CTX adds itself to the app's MCP settings and backs up the existing settings file first." }),
        el("li", { text: "Not installed: only an Install link is shown. Install the app, then return and press Connect." }),
        el("li", { text: "Restart or reload the app. On the first CTX tool call, allow the app under App permissions, then ask again if the first call was refused." }),
        el("li", { text: "Connected means the app's settings list CTX. It does not mean the app is open or that CTX tools are switched on in the current chat." })),
      el("p", { class: "small muted", text: "For an unlisted local MCP app, use Connect your app on the Connect page to copy the exact settings or write them to the app's config file path. Browser based AI services cannot start a program on your computer, so they cannot connect to CTX directly." })),
    el("details", { class: "details-panel" },
      el("summary", { text: "Manual MCP connection without the dashboard" }),
      el("p", { text: "A local MCP compatible app needs the command that starts CTX. Use the exact settings prepared on the Connect page, because the Python path and folder depend on this computer. The shape is usually:" }),
      codeBlock(manualJson),
      el("div", { class: "row" }, copyButton("Copy example settings", () => manualJson, true)),
      el("ul", null,
        el("li", { text: "Replace the command with this computer's CTX Python path, for example C:\\CTX\\.venv\\Scripts\\python.exe on Windows." }),
        el("li", { text: "Add the entry to the app's local MCP settings file, then restart or reload the app. The exact file and format vary by app; VS Code uses a servers section and a type of stdio." }),
        el("li", { text: "Use Connect an app to see the exact settings for this computer and to test that CTX starts." })))
  );

  const saveSummaryPrompt = 'Save a summary of this conversation to CTX for project "my-project", in whatever form or focus best fits what I want to keep. You decide what to include and how to organize it. Use import_summary_conversation.';
  const saveFullPrompt = 'Send every message in order as {"role": "user" | "assistant" | "tool", "content": "..."}. Mark partial work from an interrupted turn with "interrupted": true and important command results or activity with "important": true.';
  const loadPrompt = 'Load the saved CTX context for project "my-project" using load_context with mode "auto". If the handoff is budgeted and some messages are omitted or shortened, use read_conversation_messages to read the missing ranges. Summarize what you understood before continuing.';
  const manualHandoffPrompt = 'Write a complete handoff for another AI assistant that will continue this work. Include the goal, what was done, key decisions and why, files and commands involved, current status, open questions, and next steps. Do not invent anything.';

  root.append(
    sectionHead("Save context", "CTX saves only text you paste or a connected app sends"),
    el("div", { class: "grid-2" },
      el("section", { class: "panel" },
        el("h3", { text: "From the dashboard" }),
        el("ol", null,
          el("li", null, "Open ", el("a", { href: "#/import", text: "Save context" }), "."),
          el("li", { text: "Paste chat text or upload a .txt, .md, or CTX-format .json file." }),
          el("li", { text: "Choose or enter a project name and source, then save. Project names are how you find the context in another app." }),
          el("li", null, "Open ", el("a", { href: "#/library", text: "Saved items" }), " to inspect, search, copy, or delete what was saved."))),
      el("section", { class: "panel" },
        el("h3", { text: "From a connected AI app" }),
        el("ol", null,
          el("li", { text: "Connect the app and allow it under App permissions. Its first tool call waits for your decision." }),
          el("li", { text: "Copy one of the prompts below into that app and replace my-project with the same project name you will use later." }),
          el("li", { text: "The AI calls CTX to save the summary or full conversation. CTX does not read chat history or write summaries by itself." }),
          el("li", { text: "Saving a summary stores the summary only. Saving the full conversation stores the messages passed to import_conversation." })))),
    el("section", { class: "panel" },
      el("h3", { text: "Prompts for saving" }),
      el("p", { class: "small muted", text: "Edit these prompts freely. You choose what to save and how it should be organized; there is no fixed summary format." }),
      promptBlock("Save a summary in your own way", saveSummaryPrompt, "Copy save summary prompt"),
      promptBlock("Save the full conversation (for a later handoff)", saveFullPrompt, "Copy full conversation prompt"))
  );

  root.append(
    sectionHead("Transfer context", "Direct between connected apps, or copy and paste for any app"),
    el("div", { class: "grid-2" },
      el("section", { class: "panel" },
        el("h3", { text: "Direct between connected apps" }),
        el("ol", null,
          el("li", { text: "Connect both apps to CTX and allow each one under App permissions." }),
          el("li", { text: "In the source app, save context for a project using a save prompt above." }),
          el("li", { text: "In the destination app, paste the load prompt below with the same project name." }),
          el("li", { text: "The destination app calls load_context. With mode auto, CTX returns everything intact when it fits; otherwise it returns a budgeted handoff." }),
          el("li", { text: "If the handoff is budgeted, the app can call read_conversation_messages to fetch omitted ranges from the full saved transcript." }))),
      el("section", { class: "panel" },
        el("h3", { text: "Copy and paste (works everywhere)" }),
        el("ol", null,
          el("li", null, "Open ", el("a", { href: "#/transfer", text: "Share context" }), ", select saved conversations, and press Prepare context."),
          el("li", { text: "Press Copy handoff and paste the text into the destination app. CTX cannot paste into another app for you." }),
          el("li", { text: "For a web chat that cannot connect to CTX, ask it for a handoff using the other prompt below, save that reply with Save context, then share it." }),
          el("li", null, "You can also open a saved item in ", el("a", { href: "#/library", text: "Saved items" }), " and copy its text directly.")))),
    el("section", { class: "panel" },
      el("h3", { text: "Prompts for transferring" }),
      promptBlock("Load saved context in the destination app", loadPrompt, "Copy load prompt"),
      promptBlock("Ask an app without CTX for a handoff", manualHandoffPrompt, "Copy handoff prompt"))
  );

  root.append(
    sectionHead("Use the dashboard", "What each page is for"),
    el("section", { class: "panel" },
      el("ul", null,
        el("li", null, el("strong", { text: "Home" }), " — setup health, quick actions, and how your context is handled."),
        el("li", null, el("strong", { text: "Save context" }), " — paste or upload chat text into your local library."),
        el("li", null, el("strong", { text: "Saved items" }), " — search, inspect, copy, or delete saved conversations. Search uses plain words and shows excerpts, not complete transcripts."),
        el("li", null, el("strong", { text: "Connect an app" }), " — check installed apps, connect them, prepare settings for another app, and test that CTX starts."),
        el("li", null, el("strong", { text: "App permissions" }), " — allow, block, or forget apps. Apps appear after their first tool call; configured apps that have not called yet are listed separately."),
        el("li", null, el("strong", { text: "Share context" }), " — build a copyable handoff block from one or more saved conversations."),
        el("li", null, el("strong", { text: "System status" }), " — check the local database, MCP server, and connection diagnostics."),
        el("li", null, el("strong", { text: "Settings" }), " — notifications, database backup, and advanced options such as the optional proxy."))),
    el("details", { class: "details-panel" },
      el("summary", { text: "Starting and stopping the dashboard" }),
      el("p", { text: "The installed CTX app opens the dashboard at http://127.0.0.1:8765/ in an app-style window. It runs on its own without the project folder. Closing that window stops it. From a terminal, ctx-app does the same thing, and ctx-dashboard opens the same page in a normal browser tab." }),
      el("p", { class: "small muted", text: "The dashboard still runs only on this computer. The AI apps start the CTX MCP server themselves when they need it, so you do not need to start a server manually." }))
  );

  root.append(
    sectionHead("If something does not work", "Three things must be true before an app can use CTX"),
    el("section", { class: "panel" },
      el("ol", null,
        el("li", null, el("strong", { text: "Configured" }), " — the app's settings list CTX. ", el("a", { href: "#/connect", text: "Connect an app" }), " shows Connected."),
        el("li", { text: "Running — press Test CTX server on the Connect page to prove CTX starts and lists its tools." }),
        el("li", { text: "Enabled in this chat — only your AI app knows whether CTX tools are switched on. Check its tools or MCP list." })),
      el("ul", null,
        el("li", { text: "The first call is refused or waits: open App permissions, allow the app, then ask the AI to try again." }),
        el("li", { text: "The app cannot see CTX after connecting: fully restart or reload the app's MCP connections." }),
        el("li", { text: "Nothing was saved: make sure the AI actually called a CTX save tool, or paste the text with Save context." }),
        el("li", { text: "A browser based AI service cannot connect directly: use Share context or copy the saved text and paste it in." })),
      el("div", { class: "row" },
        el("a", { class: "btn btn-secondary", href: "#/apps", text: "Manage app permissions" }),
        el("a", { href: "#/status", text: "Open System status" })))
  );
  return root;
};

views.import = async function () {
  const root = el("div", null,
    pageHead("Library", "Import chat text", "Save chat text or a summary to CTX. It stores exactly what you paste or upload, and nothing else."));
  let projects = [];
  try { projects = (await api("/api/projects")).projects; } catch (err) { root.append(notice("error", "Could not load your projects", err.message)); }

  const resultBox = el("div");
  const modeInput = (value, label) => el("label", null,
    el("input", { type: "radio", name: "mode", value, checked: value === "paste" }),
    el("span", { text: label }));
  const project = el("input", { id: "f-project", type: "text", list: "project-list", required: true, autocomplete: "off", value: recall("project"), placeholder: "my-app" });
  const title = el("input", { id: "f-title", type: "text", required: true, autocomplete: "off", placeholder: "Why we chose SQLite" });
  const source = el("input", { id: "f-source", type: "text", list: "source-list", required: true, autocomplete: "off", value: recall("source") || "Pasted text" });
  const convId = el("input", { id: "f-cid", type: "text", autocomplete: "off", placeholder: "Optional" });
  const text = el("textarea", { id: "f-text", placeholder: "Paste the chat text or summary here" });
  const count = el("p", { class: "hint", id: "f-count", text: "0 characters" });
  const file = el("input", { id: "f-file", type: "file", accept: ".txt,.md,.markdown,.json" });
  const fileNote = el("p", { class: "hint", text: "Supported files: .txt, .md, and CTX-format .json (which keeps each message separate). Files up to 6 MB." });
  const pasteField = el("div", { class: "field" }, el("label", { for: "f-text", text: "Chat text" }), text, count);
  const fileField = el("div", { class: "field", hidden: true }, el("label", { for: "f-file", text: "Choose a file" }),
    el("div", { class: "import-file-drop" }, file, fileNote));
  const submit = el("button", { type: "submit", class: "import-submit", text: "Save to CTX" });

  text.addEventListener("input", () => { count.textContent = text.value.length.toLocaleString() + " characters"; });
  const sourcePanel = el("section", { class: "panel import-source-panel" },
    el("div", { class: "import-panel-head" },
      el("span", { class: "import-step", "aria-hidden": "true", text: "1" }),
      el("div", null,
        el("h2", { text: "Add the text" }),
        el("p", { class: "small muted", text: "Paste a chat or summary, or upload a supported file." }))),
    el("fieldset", { class: "import-mode" },
      el("legend", { text: "How will you add it?" }),
      el("div", { class: "segmented" }, modeInput("paste", "Paste text"), modeInput("file", "Upload a file"))),
    pasteField, fileField);
  const detailsPanel = el("section", { class: "panel import-details-panel" },
    el("div", { class: "import-panel-head" },
      el("span", { class: "import-step", "aria-hidden": "true", text: "2" }),
      el("div", null,
        el("h2", { text: "Organize the save" }),
        el("p", { class: "small muted", text: "How you will find it later." }))),
    el("div", { class: "field" }, el("label", { for: "f-project", text: "Project" }), project,
      el("p", { class: "hint", text: "Groups related chats." })),
    el("div", { class: "field" }, el("label", { for: "f-source", text: "Source" }), source),
    el("div", { class: "field" }, el("label", { for: "f-title", text: "Title" }), title,
      el("p", { class: "hint", text: "Required unless uploading." })),
    el("details", { class: "import-more" }, el("summary", { text: "More options" }),
      el("div", { class: "field" }, el("label", { for: "f-cid", text: "Conversation ID" }), convId,
        el("p", { class: "hint", text: "Saving again with the same project, source and ID replaces the earlier copy. Leave blank and CTX uses a fingerprint of the text." }))),
    submit,
    el("p", { class: "hint import-submit-note", text: "Saved locally to your CTX library on this computer." }));
  const form = el("form", { class: "import-form", novalidate: true },
    sourcePanel, detailsPanel,
    el("datalist", { id: "project-list" }, projects.map((p) => el("option", { value: p.project_id }))),
    el("datalist", { id: "source-list" }, ["ChatGPT", "Claude", "VS Code Copilot Chat", "Pasted text", "File"].map((v) => el("option", { value: v }))));

  form.addEventListener("change", (e) => {
    if (e.target.name === "mode") {
      const fileMode = e.target.value === "file";
      pasteField.hidden = fileMode;
      fileField.hidden = !fileMode;
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    resultBox.replaceChildren();
    const fileMode = form.elements.mode.value === "file";
    const problems = [];
    if (!project.value.trim()) problems.push("Enter a project name.");
    if (!source.value.trim()) problems.push("Enter where the text came from.");
    if (!title.value.trim() && !fileMode) problems.push("Enter a title.");
    if (!fileMode && !text.value.trim()) problems.push("Paste some text to save.");
    if (fileMode && !file.files[0]) problems.push("Choose a file.");
    if (fileMode && file.files[0] && file.files[0].size > 6 * 1048576) problems.push("That file is larger than 6 MB. Use ctx-import in a terminal for big files.");
    if (problems.length) {
      resultBox.replaceChildren(notice("error", "Not saved", el("ul", null, problems.map((p) => el("li", { text: p })))));
      announce("Not saved. " + problems.join(" "));
      return;
    }
    const body = { project_id: project.value, source: source.value, title: title.value, conversation_id: convId.value || undefined };
    try {
      await withBusy(submit, "Saving…", async () => {
        if (fileMode) {
          const f = file.files[0];
          body.file_name = f.name;
          body.file_text = decodeBuffer(await f.arrayBuffer());
          if (!body.title) delete body.title;
        } else {
          body.text = text.value;
        }
        const data = await api("/api/import", { method: "POST", body });
        remember("project", data.imports[0].project_id);
        remember("source", source.value);
        resultBox.replaceChildren(importSuccess(data.imports));
        announce("Saved.");
      });
    } catch (err) {
      resultBox.replaceChildren(notice("error", "Not saved", err.message, " Nothing was written to your database."));
      announce("Not saved. " + err.message);
    }
  });
  root.append(form, resultBox);
  return root;
};

function decodeBuffer(buffer) {
  const bytes = new Uint8Array(buffer);
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder("utf-16be").decode(bytes);
  try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
  catch (err) { return new TextDecoder("windows-1252").decode(bytes); }
}

function importSuccess(imports) {
  const first = imports[0];
  const box = notice("ok", imports.length > 1 ? "Saved " + imports.length + " conversations" : (first.status === "updated" ? "Replaced the earlier copy" : "Saved"));
  for (const r of imports) {
    const what = r.record_kind === "transcript"
      ? plural(r.saved_count, "passage") + " of one transcript"
      : plural(r.saved_count, "message");
    box.append(el("dl", { class: "facts" },
      el("dt", { text: "Title" }), el("dd", { text: r.title }),
      el("dt", { text: "Project" }), el("dd", { text: r.project_id }),
      el("dt", { text: "Source" }), el("dd", { text: r.source }),
      el("dt", { text: "What was saved" }), el("dd", { text: what + ", " + r.saved_characters.toLocaleString() + " characters" }),
      el("dt", { text: "Stored in" }), el("dd", { class: "mono", text: r.database_path })));
  }
  box.append(el("p", { class: "small", text: first.note }),
    el("div", { class: "row" },
      el("a", { href: "#/library/" + first.record_id, text: "See what was saved" })));
  return box;
}

views.search = async function () {
  const root = el("div", null,
    pageHead("Library", "Search saved context", "Type a few words about what you are looking for. CTX looks for those words in the text you saved."));
  let projects = [];
  try { projects = (await api("/api/projects")).projects; }
  catch (err) { root.append(notice("error", "Could not load your projects", err.message)); return root; }
  if (!projects.length) {
    root.append(notice("info", "Nothing is saved yet", el("p", null, "Save a chat first, then come back to search it. ", el("a", { href: "#/import", text: "Import chat text" }), ".")));
    return root;
  }
  const wanted = recall("project");
  const select = el("select", { id: "s-project" }, projects.map((p) =>
    el("option", { value: p.project_id, selected: p.project_id === wanted, text: p.project_id + " (" + plural(p.conversation_count, "conversation") + ")" })));
  const query = el("input", { id: "s-query", type: "search", required: true, autocomplete: "off", placeholder: "for example: why we chose sqlite" });
  const go = el("button", { type: "submit", text: "Search saved context" });
  const out = el("div", { "aria-live": "polite" });
  const form = el("form", { novalidate: true },
    el("div", { class: "two" },
      el("div", { class: "field" }, el("label", { for: "s-project", text: "Project" }), select),
      el("div", { class: "field" }, el("label", { for: "s-query", text: "What are you looking for?" }), query)),
    go);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!query.value.trim()) {
      out.replaceChildren(notice("error", "Type a few words to search for."));
      return;
    }
    remember("project", select.value);
    out.replaceChildren(el("p", { class: "muted", text: "Searching…" }));
    try {
      await withBusy(go, "Searching…", async () => {
        const data = await api("/api/search?limit=8&project=" + encodeURIComponent(select.value) + "&q=" + encodeURIComponent(query.value));
        out.replaceChildren(renderResults(data));
        announce(plural(data.result_count, "excerpt") + " found.");
      });
    } catch (err) {
      out.replaceChildren(notice("error", "The search did not run", err.message));
      announce("The search did not run.");
    }
  });
  root.append(el("div", { class: "panel form-panel" }, form), out);
  return root;
};

function renderResults(data) {
  const box = el("div", { class: "results" });
  if (!data.result_count) {
    box.append(notice("info", "No matching excerpts", el("p", { text: data.hint || "Nothing matched." }),
      el("p", { class: "small", text: "Tip: use one or two distinctive words. Search matches the words you type, not the idea behind them." })));
    return box;
  }
  box.append(el("div", { class: "results-head" },
    el("div", null,
      el("h2", { text: plural(data.result_count, "excerpt") + " from " + data.project_id }),
      el("p", { class: "muted", text: "These are historical excerpts from text you saved, not complete conversations. They may be out of date." })),
    copyButton("Copy all excerpts", () => allExcerptsText(data), true)));
  if (data.used_any_word_fallback) {
    box.append(notice("warn", null, "No saved text contained all of your words, so these match some of them."));
  }
  data.results.forEach((r, index) => box.append(resultCard(r, index + 1)));
  return box;
}

function allExcerptsText(data) {
  const lines = ["Context from CTX (project: " + data.project_id + "). These are historical excerpts from my saved notes, not complete transcripts and possibly out of date.", ""];
  data.results.forEach((r, i) => {
    lines.push((i + 1) + ". " + r.title + " (" + r.source + ", saved " + fmtDate(r.saved_at) + ")", r.excerpt, "");
  });
  return lines.join("\n");
}

function resultCard(r, number) {
  const full = el("div", { class: "full", hidden: true });
  const toggle = el("button", { type: "button", class: "quiet", "aria-expanded": "false", text: "Show the full saved passage" });
  let loaded = false;
  toggle.addEventListener("click", async () => {
    const opening = full.hidden;
    if (opening && !loaded) {
      try {
        const data = await withBusy(toggle, "Loading…", () => api("/api/conversations/" + r.record_id));
        const msg = data.conversation.messages.find((m) => m.position === r.position);
        full.replaceChildren(
          el("p", { class: "small muted", text: "This is the whole passage as it was saved. It is part of one saved item, which may itself be a summary." }),
          el("pre", { text: msg ? msg.content : "(this passage is no longer saved)" }),
          el("a", { href: "#/library/" + r.record_id, text: "Open the whole saved item" }));
        loaded = true;
      } catch (err) {
        full.replaceChildren(notice("error", "Could not load it", err.message));
      }
    }
    full.hidden = !opening;
    toggle.setAttribute("aria-expanded", String(opening));
    toggle.textContent = opening ? "Hide the full saved passage" : "Show the full saved passage";
  });
  const excerpt = el("p", { class: "excerpt" }, r.excerpt_parts.map((p) => (p.match ? el("mark", { text: p.text }) : p.text)));
  return el("article", { class: "result", "aria-label": "Result " + number },
    el("h3", null, r.title, el("span", { class: "tag", text: "historical excerpt" })),
    el("p", { class: "meta", text: r.source + " · " + (r.record_kind === "transcript" ? "transcript" : (SECTION_TITLES[r.role] || r.role)) + " · saved " + fmtDate(r.saved_at) }),
    excerpt,
    el("div", { class: "row" }, copyButton("Copy excerpt", () => r.excerpt, true), toggle),
    full);
}

views.library = async function (param) {
  if (param) return libraryDetail(param);
  const root = el("div", null,
    pageHead("Library", "Saved library", "Everything CTX has saved on this computer. Open an item to read exactly what was stored, or delete it."));
  let data;
  try { data = await api("/api/conversations"); }
  catch (err) { root.append(notice("error", "Could not load the library", err.message)); return root; }
  if (!data.conversations.length) {
    root.append(notice("info", "Nothing is saved yet", el("a", { href: "#/import", text: "Import chat text" })));
    return root;
  }
  const byProject = new Map();
  data.conversations.forEach((c) => { if (!byProject.has(c.project_id)) byProject.set(c.project_id, []); byProject.get(c.project_id).push(c); });
  for (const [project, items] of byProject) {
    const del = el("button", { type: "button", class: "danger", text: "Delete project", onclick: async () => {
      if (!window.confirm("Delete the project '" + project + "' and all " + plural(items.length, "saved item") + " in it? This cannot be undone.")) return;
      try { await api("/api/projects/" + encodeURIComponent(project), { method: "DELETE" }); announce("Project deleted."); await render(); }
      catch (err) { alert("Not deleted: " + err.message); }
    } });
    root.append(el("section", { class: "project-group" },
      el("div", { class: "group-head" },
        el("h2", { text: project }),
        el("div", { class: "group-meta" },
          el("span", { class: "project-count", text: plural(items.length, "saved item") }),
          del)),
      el("ul", { class: "project-items" }, items.map((c) => el("li", null,
        el("a", { class: "item-link", href: "#/library/" + c.record_id, text: c.title }),
        el("span", { class: "item-meta", text: c.source + " · " + plural(c.passage_count, c.kind === "transcript" ? "passage" : c.kind === "summary" ? "section" : "message") + " · saved " + fmtDate(c.updated_at) }))))));
  }
  return root;
};

async function libraryDetail(id) {
  const root = el("div");
  const back = el("p", { class: "back-link" }, el("a", { href: "#/library", text: "← Back to the library" }));
  let c;
  try { c = (await api("/api/conversations/" + encodeURIComponent(id))).conversation; }
  catch (err) { root.append(back, notice("error", "Could not open that item", err.message)); return root; }
  const isTranscript = c.kind === "transcript";
  const isSummary = c.kind === "summary";
  const label = (m) => (isSummary ? (SECTION_TITLES[m.role] || m.role) : m.role);
  const joined = isTranscript ? c.messages.map((m) => m.content).join("")
    : isSummary ? c.messages.map((m) => "## " + label(m) + "\n" + m.content).join("\n\n")
    : c.messages.map((m) => m.role + ": " + m.content).join("\n\n");
  const del = el("button", { type: "button", class: "danger", text: "Delete this item", onclick: async () => {
    if (!window.confirm("Delete '" + c.title + "'? This cannot be undone.")) return;
    try { await api("/api/conversations/" + c.record_id, { method: "DELETE" }); announce("Deleted."); location.hash = "#/library"; }
    catch (err) { alert("Not deleted: " + err.message); }
  } });
  root.append(back,
    pageHead("Saved item", c.title),
    el("dl", { class: "facts" },
      el("dt", { text: "Project" }), el("dd", { text: c.project_id }),
      el("dt", { text: "Source" }), el("dd", { text: c.source }),
      el("dt", { text: "Saved" }), el("dd", { text: fmtDate(c.updated_at) }),
      el("dt", { text: "Stored as" }), el("dd", { text: isTranscript ? "One transcript, split into " + plural(c.messages.length, "passage") + " for searching" : isSummary ? "A structured summary with " + plural(c.messages.length, "section") : plural(c.messages.length, "message") }),
      el("dt", { text: "Conversation ID" }), el("dd", { class: "mono", text: c.conversation_id })),
    el("div", { class: "row detail-actions" }, copyButton("Copy all saved text", () => joined), del),
    sectionHead("What was saved"),
    el("div", { class: "panel" },
      isTranscript ? el("pre", { text: joined })
        : c.messages.map((m) => el("div", { class: "msg" }, el("div", { class: "role", text: label(m) }), el("pre", { text: m.content })))));
  return root;
}



views.transfer = async function () {
  const root = el("div", null, pageHead("AI transfer", "Share saved context", "Choose saved conversations, prepare a handoff, then paste it into the destination AI app or CLI."));
  let conversations;
  try { conversations = (await api("/api/conversations")).conversations; }
  catch (err) { root.append(notice("error", "Could not load saved conversations", err.message)); return root; }
  if (!conversations.length) {
    root.append(notice("info", "Nothing to share yet", el("a", { href: "#/import", text: "Save a conversation first" })));
    return root;
  }
  const checks = conversations.map((item) => el("label", { class: "choice" }, el("input", { type: "checkbox", value: String(item.record_id) }), el("span", null, item.title, el("span", { class: "muted small", text: " · " + item.source + " · " + item.project_id }))));
  const destination = el("input", { id: "transfer-destination", type: "text", placeholder: "Codex, OpenCode, or another local app", value: recall("transfer-destination") });
  const output = el("div", { "aria-live": "polite" });
  const button = el("button", { type: "button", text: "Prepare context", onclick: async () => {
    const ids = checks.map((row) => row.querySelector("input")).filter((input) => input.checked).map((input) => input.value);
    if (!ids.length) { output.replaceChildren(notice("warn", "Select at least one saved conversation")); return; }
    remember("transfer-destination", destination.value);
    try {
      const result = await withBusy(button, "Preparing…", () => api("/api/handoff?ids=" + ids.join(",") + "&destination=" + encodeURIComponent(destination.value)));
      const text = el("textarea", { rows: "14", readonly: true, "aria-label": "Prepared context" });
      text.value = result.text;
      output.replaceChildren(el("p", { class: "small muted", text: result.item_count + " saved items · " + result.characters.toLocaleString() + " characters" }), text,
        copyButton("Copy handoff", () => result.text),
        notice("info", "Paste this into the destination app", "CTX cannot insert text directly into another app or CLI.") );
    } catch (err) { output.replaceChildren(notice("error", "Could not prepare the handoff", err.message)); }
  } });
  root.append(sectionHead("1 · Choose conversations"), el("fieldset", { class: "panel transfer-list" }, checks),
    el("section", { class: "panel" }, el("div", { class: "field" }, el("label", { for: "transfer-destination", text: "Destination app or CLI (optional)" }), destination), button), output);
  return root;
};

views.apps = async function () {
  const root = el("div", null, pageHead("Connections", "Connected apps", "Review which AI applications and command-line tools may use your local CTX library. Each client appears here after its first tool call."));
  let data;
  try { data = await api("/api/apps"); } catch (err) { root.append(notice("error", "Could not load the app list", err.message)); return root; }
  if (!data.approval_required) root.append(notice("warn", "Approval is switched off", "CTX is set to allow every app (CTX_APP_APPROVAL=off). The list below is only a record."));
  root.append(el("p", { class: "small muted", text: "An app tells CTX its own name, and CTX cannot prove the name is true. This stops an app you did not mean to connect. It does not protect you from hostile software already running on your computer." }));
  const act = async (path, body, message) => {
    try { await api(path, { method: "POST", body }); announce(message); await render(); }
    catch (err) { window.alert("Not changed: " + err.message); }
  };
  const label = { pending: "Waiting for your decision", allowed: "Allowed", denied: "Blocked" };
  const badge = { pending: "wait", allowed: "ok", denied: "bad" };
  const isCli = (name) => /opencode|claude\s*code|codex\s*cli|aider/i.test(name);
  const appClients = data.apps.filter((a) => !isCli(a.name));
  const cliClients = data.apps.filter((a) => isCli(a.name));
  for (const clientName of (data.configured_clients || [])) {
    if (!cliClients.some((a) => a.name.toLowerCase().includes(clientName.toLowerCase()))) {
      cliClients.push({ name: clientName, status: "configured", last_tool: "not called yet", last_seen: "Configured in OpenCode settings" });
    }
  }
  function appCard(a) {
    return el("div", { class: "layer app-card" },
      el("div", { class: "item-head" }, el("h3", { text: a.name }), el("span", { class: "badge badge-" + (badge[a.status] || "wait"), text: a.status === "configured" ? "Configured · not used yet" : label[a.status] })),
      el("p", { class: "small muted", text: "Last tool: " + (a.last_tool || "none") + " · last seen " + fmtDate(a.last_seen) }),
      el("div", { class: "row" },
        a.status === "configured" ? el("span", { class: "small muted", text: "Restart OpenCode and call a CTX tool to enable permission controls here." }) : null,
        a.status !== "configured" && a.status !== "allowed" ? el("button", { type: "button", text: "Allow", onclick: () => act("/api/apps/set", { name: a.name, status: "allowed" }, a.name + " allowed.") }) : null,
        a.status !== "configured" && a.status !== "denied" ? el("button", { type: "button", class: "quiet", text: "Block", onclick: () => act("/api/apps/set", { name: a.name, status: "denied" }, a.name + " blocked.") }) : null,
        a.status !== "configured" ? el("button", { type: "button", class: "danger", text: "Forget this app", onclick: () => act("/api/apps/remove", { name: a.name }, a.name + " forgotten.") }) : null));
  }
  root.append(sectionHead("AI applications", "Installed desktop apps connected to CTX"), appClients.length
    ? el("div", { class: "apps-list" }, ...appClients.map(appCard))
    : notice("info", "No AI applications connected", "Connect an AI app first. It appears here after its first CTX tool call."));
  root.append(sectionHead("AI CLI tools", "For example, OpenCode. These use the same library and permissions."), cliClients.length
    ? el("div", { class: "apps-list" }, ...cliClients.map(appCard))
    : notice("info", "No AI CLI tools connected", "Connect a CLI tool first. It appears here after its first CTX tool call."));
  return root;
};

/* ---------- connection checks (shared by Connect and Status) ---------- */
function renderProbe(p) {
  const ok = p.started && !p.error;
  const box = notice(ok ? "ok" : "error", ok ? "CTX started and answered" : "CTX did not start properly");
  if (ok) box.append(el("p", { text: "It offers these tools: " + p.tools.join(", ") + ". This proves CTX can run. It does not prove your AI app is using it." }));
  else box.append(el("p", { text: p.error || "No answer." }));
  if (p.stderr) box.append(el("p", { class: "small", text: "What CTX printed while starting:" }), el("pre", { text: p.stderr }));
  if (!ok) box.append(el("p", { class: "small", text: "Common fixes: run python -m pip install -e . in the CTX folder, then try again." }));
  return box;
}

function renderConfigCheck(c) {
  if (!c.checked) return notice("info", null, c.detail);
  return notice(c.configured && !c.command_warning ? "ok" : (c.configured ? "warn" : "error"), c.configured ? "CTX is listed in your VS Code settings" : "CTX is not set up there yet",
    el("p", { text: c.detail }), el("p", { class: "small mono", text: c.config_path }));
}

function layerPanel(title, who, body, controls) {
  return el("div", { class: "layer" }, el("h3", { text: title }), el("p", { class: "small muted", text: who }), el("p", { text: body }), controls);
}

views.connect = async function () {
  const root = el("div", { class: "connect-page" },
    pageHead("Connections", "Connect an app", "Connect an AI application or terminal agent installed on this computer. Browser based AI services cannot connect to CTX."),
    notice("info", "Local apps only",
      el("p", { text: "CTX connects to apps and agents running on this computer. If the app you want is not installed, install it first, then return here." }),
      el("a", { href: "#/help", text: "Open the help guide" })));

  /* step 1 */
  const probeOut = el("div");
  const probeBtn = el("button", { type: "button", text: "Test that CTX can start", onclick: async () => {
    probeOut.replaceChildren(el("p", { class: "muted", text: "Starting CTX…" }));
    try { await withBusy(probeBtn, "Testing…", async () => { probeOut.replaceChildren(renderProbe(await api("/api/connect/probe", { method: "POST", body: {} }))); }); }
    catch (err) { probeOut.replaceChildren(notice("error", "The test could not run", err.message)); }
  } });
  root.append(el("details", { class: "details-panel connect-diagnostic" }, el("summary", { text: "Test CTX server" }),
    el("section", { class: "panel" }, el("p", { class: "muted", text: "This starts CTX, checks its tools, then stops the test process." }), probeBtn, probeOut)));

  /* step 2 */
  root.append(sectionHead("Installed AI applications", "Desktop editors and native apps"));
  const workspace = el("input", { id: "c-ws", type: "text", autocomplete: "off", placeholder: "Workspace folder (for VS Code, Cursor, Zed, Continue)", value: recall("workspace") });
  const clientPanels = new Map();
  let clientRefreshBusy = false;
  function showClientState(panel, client) {
    const connected = Boolean(client.installed && client.configured && !client.error);
    if (client.error) {
      panel.status.replaceChildren(el("span", { class: "badge badge-bad", text: "Status unavailable" }));
      panel.detail.textContent = "Could not read this app's settings: " + client.error;
      panel.button.hidden = false;
      panel.button.disabled = false;
      panel.button.textContent = "Retry check";
      panel.button.title = "Check this app again";
      panel.button.onclick = panel.retry;
      panel.installLink.hidden = true;
      return;
    }
    if (connected) {
      panel.status.replaceChildren(el("span", { class: "badge badge-ok", text: "Connected" }));
      panel.detail.textContent = "CTX is in the app settings" + (client.config_path ? " (" + client.config_path + ")" : "") + ". Restart the app if it is already open.";
      panel.button.hidden = true;
      panel.installLink.hidden = true;
      return;
    }
    if (client.installed) {
      const needsWorkspace = ["vscode", "cursor", "zed", "continue"].includes(client.app) && !workspace.value.trim();
      panel.status.replaceChildren(el("span", { class: "badge badge-wait", text: "Ready to connect" }));
      panel.detail.textContent = needsWorkspace
        ? "Enter the workspace folder you use in " + client.label + " to connect."
        : "CTX will add its MCP connection to " + (client.config_path || "the app's user settings") + ".";
      panel.button.hidden = false;
      panel.button.disabled = needsWorkspace;
      panel.button.textContent = "Connect";
      panel.button.title = needsWorkspace ? "Enter the " + client.label + " workspace folder first" : "Add CTX to this app's settings";
      panel.button.onclick = panel.connect;
      panel.installLink.hidden = true;
      return;
    }
    panel.status.replaceChildren(el("span", { class: "badge badge-bad", text: "Not installed" }));
    panel.detail.textContent = "Install " + client.label + " first, then return here to connect it.";
    panel.button.hidden = true;
    panel.installLink.hidden = false;
  }
  async function refreshClientStates() {
    if (clientRefreshBusy) return;
    clientRefreshBusy = true;
    try {
      const data = await api("/api/connect/clients?workspace=" + encodeURIComponent(workspace.value.trim()));
      for (const client of data.clients || []) {
        const panel = clientPanels.get(client.app);
        if (!panel) continue;
        if (client.app === "codex" && panel.node) {
          const modes = client.modes || [];
          const target = modes.includes("desktop") ? appGrid : modes.includes("cli") ? agentGrid : appGrid;
          if (panel.node.parentElement !== target) target.append(panel.node);
        }
        showClientState(panel, client);
      }
    } catch (err) {
      for (const panel of clientPanels.values()) {
        panel.status.replaceChildren(el("span", { class: "badge badge-bad", text: "Check failed" }));
        panel.detail.textContent = "Could not check app status: " + err.message;
        panel.button.hidden = false;
        panel.button.disabled = false;
        panel.button.textContent = "Retry check";
        panel.button.title = "Check this app again";
        panel.button.onclick = panel.retry;
        panel.installLink.hidden = true;
      }
    } finally {
      clientRefreshBusy = false;
    }
  }
  function nativeMcpPanel(app, title, restartText, installUrl) {
    const result = el("div", { "aria-live": "polite" });
    const status = el("div", { class: "client-status", "aria-live": "polite" }, el("span", { class: "badge badge-wait", text: "Checking…" }));
    const detail = el("p", { class: "small muted", text: "Checking whether this app is installed and connected…" });
    const button = el("button", { type: "button", disabled: true, hidden: true, text: "Connect", onclick: connect });
    const retry = async () => {
      button.disabled = true;
      button.textContent = "Checking…";
      await refreshClientStates();
    };
    async function connect() {
      result.replaceChildren(el("p", { class: "muted", text: "Checking whether " + title + " is installed…" }));
      try {
        await withBusy(button, "Checking…", async () => {
          const data = await api("/api/connect/clients?workspace=" + encodeURIComponent(workspace.value.trim()));
          const client = (data.clients || []).find((item) => item.app === app);
          const panel = clientPanels.get(app);
          if (client && panel) showClientState(panel, client);
          if (!client || !client.installed) {
            result.replaceChildren(notice("warn", title + " is not installed",
              el("p", { text: "Install " + title + " on this computer first, then return here and press Connect." }),
              el("a", { class: "btn btn-secondary", href: installUrl, target: "_blank", rel: "noopener noreferrer", text: "Install " + title })));
            return;
          }
          if (client.error) {
            result.replaceChildren(notice("error", "Could not check " + title + "'s settings", client.error));
            return;
          }
          if (client.configured) {
            result.replaceChildren(notice("ok", title + " is already connected for CTX",
              el("p", { text: "CTX is already listed in " + (client.config_path || "its settings") + "." })));
            return;
          }
          result.replaceChildren(el("p", { class: "muted", text: "Updating the app's MCP settings…" }));
          const installed = await api("/api/connect/install", { method: "POST", body: { app, workspace: workspace.value.trim() } });
          const extResults = installed.extensions || [];
          const extText = extResults.map((item) => {
            if (item.status === "already_connected") return item.label + " (already connected)";
            if (item.status === "error") return item.label + " (failed: " + (item.error || "could not configure") + ")";
            return item.label + " (connected)";
          }).join(", ");
          const extLine = extText ? el("p", { text: "Detected editor extensions: " + extText + "." }) : null;
          result.replaceChildren(notice("ok", title + " is configured for CTX",
            el("p", null, "Settings saved to ", el("span", { class: "mono", text: installed.config_path }), "."),
            el("p", { text: installed.restart || restartText }),
            ...(extLine ? [extLine] : []),
            el("p", { text: "The first CTX tool call may wait for approval under App permissions." })));
          announce(title + " configured for CTX.");
          await refreshClientStates();
        });
      } catch (err) {
        result.replaceChildren(notice("error", "Could not connect " + title, err.message));
      }
    }
    const installLink = el("a", { class: "btn btn-secondary", href: installUrl, target: "_blank", rel: "noopener noreferrer", text: "Install " + title });
    installLink.hidden = true;
    const node = el("div", { class: "panel" }, el("span", { class: "provider-icon", "aria-hidden": "true", text: title.slice(0, 1).toUpperCase() }), el("h3", { text: title }),
      status, detail, button, installLink, result);
    clientPanels.set(app, { status, detail, button, connect, retry, installLink, node });
    return node;
  }
  const codingClients = [
    ["claude", "Claude Desktop", "Fully quit and reopen Claude Desktop.", "https://claude.ai/download"],
    ["chatgpt", "ChatGPT desktop · Work locally", "Restart ChatGPT, then use Codex or Work with Work locally selected.", "https://chatgpt.com/download/"],
    ["codex", "Codex (app or CLI)", "Restart the Codex app or CLI to load CTX.", "https://openai.com/codex/"],
    ["antigravity", "Antigravity", "Restart Antigravity or reload its MCP connections.", "https://antigravity.google/download"],
    ["claude-code", "Claude Code", "Restart Claude Code and check `/mcp`.", "https://docs.anthropic.com/en/docs/claude-code/setup"],
    ["opencode", "OpenCode", "Restart OpenCode and verify with `opencode mcp list`.", "https://opencode.ai/download"],
    ["cline", "Cline", "Reload or restart your editor so Cline reads its MCP settings.", "https://marketplace.visualstudio.com/items?itemName=saoudrizwan.claude-dev"],
    ["roo-code", "Roo Code", "Reload or restart your editor so Roo Code reads its MCP settings.", "https://marketplace.visualstudio.com/items?itemName=RooVeterinaryInc.roo-cline"],
    ["continue", "Continue", "Reload or restart Continue; MCP tools work in Agent mode.", "https://marketplace.visualstudio.com/items?itemName=Continue.continue"],
    ["vscode", "VS Code · Copilot Chat", "Restart the MCP server; enable CTX in Copilot Agent mode.", "https://code.visualstudio.com/download"],
    ["cursor", "Cursor", "Restart Cursor and enable CTX from its MCP tools panel.", "https://cursor.com/downloads"],
    ["zed", "Zed", "Restart Zed and enable CTX in Agent settings.", "https://zed.dev/download"],
  ];
  const desktopApps = ["claude", "chatgpt", "codex", "antigravity", "cline", "roo-code", "continue", "vscode", "cursor", "zed"];
  const appClients = codingClients.filter(([app]) => desktopApps.includes(app));
  const agentClients = codingClients.filter(([app]) => !desktopApps.includes(app));
  const appGrid = el("div", { class: "native-app-grid provider-grid" }, appClients.map(([app, title, restart, url]) => nativeMcpPanel(app, title, restart, url)));
  const agentGrid = el("div", { class: "native-app-grid provider-grid" }, agentClients.map(([app, title, restart, url]) => nativeMcpPanel(app, title, restart, url)));
  const workspaceField = el("div", { class: "field workspace-connect" }, el("label", { for: "c-ws", text: "Workspace folder" }), workspace,
      el("p", { class: "hint", text: "Required for VS Code, Cursor, Zed, and Continue. Each window gets its own config for the folder you enter; repeat for another folder. Connecting VS Code, Cursor, or Zed also detects installed AI extensions and connects supported ones automatically." }));
  root.append(workspaceField,
    el("p", { class: "hint", text: "ChatGPT desktop shares its MCP settings with Codex. In ChatGPT, choose Codex or Work with Work locally selected. Standard Chat, cloud Work and ChatGPT web use remote plugins and cannot load the local CTX server directly." }),
    appGrid, sectionHead("Terminal agents", "Command line AI tools installed on this computer"), agentGrid);
  refreshClientStates();
  const statusPoll = window.setInterval(() => {
    if (document.visibilityState === "visible" && document.querySelector("#view")?.contains(root)) refreshClientStates();
  }, 5000);
  window.addEventListener("pagehide", () => window.clearInterval(statusPoll), { once: true });
  const pathOut = el("p", { class: "mono small" });
  const codeOut = el("div");
  const copyOut = el("div");
  const checkOut = el("div");
  let current = null;
  async function refresh() {
    try {
      current = await api("/api/connect?workspace=" + encodeURIComponent(workspace.value.trim()));
      pathOut.textContent = current.vscode_config_path;
      codeOut.replaceChildren(codeBlock(current.vscode_config));
      copyOut.replaceChildren(copyButton("Copy setup instructions", () => current.instructions));
    } catch (err) { codeOut.replaceChildren(notice("error", "Could not prepare the setup text", err.message)); }
  }
  let timer = null;
  workspace.addEventListener("input", () => { remember("workspace", workspace.value); window.clearTimeout(timer); timer = window.setTimeout(() => { refresh(); refreshClientStates(); }, 250); });
  const checkBtn = el("button", { type: "button", class: "quiet", text: "Check my VS Code setup", onclick: async () => {
    try { await withBusy(checkBtn, "Checking…", async () => { checkOut.replaceChildren(renderConfigCheck(await api("/api/connect/check", { method: "POST", body: { workspace: workspace.value } }))); }); }
    catch (err) { checkOut.replaceChildren(notice("error", "The check could not run", err.message)); }
  } });
  const vscode = el("div", { class: "panel" },
    el("h3", { text: "VS Code (Copilot Chat)" }),
    el("div", { class: "field" }, el("label", { for: "c-ws", text: "Your workspace folder (optional)" }), workspace,
      el("p", { class: "hint", text: "The folder you open in VS Code. Filling it in shows the exact file location and lets CTX check it." })),
    el("p", { text: "Create this file. The folder name starts with a dot:" }), pathOut,
    el("p", { text: "Put this inside it:" }), codeOut, copyOut,
    el("ol", null,
      el("li", { text: "Open your workspace folder in VS Code." }),
      el("li", { text: "Save the file above, then start or restart the server named ctx in VS Code's MCP server list." }),
      el("li", { text: "Open Copilot Chat in Agent mode and switch the CTX tools on for that chat. Button names can differ between VS Code versions." })),
    checkBtn, checkOut,
    el("p", { class: "small muted", text: "Connecting VS Code does not connect any other app." }));
  const customName = el("input", { id: "custom-app-name", type: "text", placeholder: "e.g. My AI editor", autocomplete: "off", value: recall("custom-app") });
  const customPath = el("input", { id: "custom-app-path", type: "text", placeholder: "Path to its MCP config file (optional)", autocomplete: "off", value: recall("custom-app-path") });
  const customOut = el("div", { "aria-live": "polite" });
  const customSnippet = el("pre", { text: "Preparing MCP settings…" });
  const customCopy = el("div");
  const customBuild = el("button", { type: "button", text: "Prepare MCP config", onclick: async () => {
    const name = customName.value.trim();
    const configPath = customPath.value.trim();
    if (!name) { customOut.replaceChildren(notice("warn", "Enter your app name first")); return; }
    remember("custom-app", name);
    remember("custom-app-path", configPath);
    const cfg = current ? JSON.parse(current.generic_config) : null;
    if (!cfg) { customOut.replaceChildren(notice("error", "Could not load the CTX settings")); return; }
    const text = JSON.stringify(cfg, null, 2);
    customSnippet.replaceChildren(el("code", { text }));
    customCopy.replaceChildren(copyButton("Copy settings", () => text, true));
    if (!configPath) {
      customOut.replaceChildren(notice("info", "Settings ready for " + name,
        el("p", { text: "Add this mcpServers entry to the app's local MCP settings, or enter the app's config file path above and let CTX write it for you." })));
      return;
    }
    try {
      customOut.replaceChildren(el("p", { class: "muted", text: "Writing CTX settings…" }));
      const saved = await withBusy(customBuild, "Writing…", () => api("/api/connect/custom", { method: "POST", body: { app: name, config_path: configPath } }));
      customOut.replaceChildren(notice("ok", name + " is configured for CTX",
        el("p", null, "Settings saved to ", el("span", { class: "mono", text: saved.config_path }), "."),
        el("p", { text: saved.restart }),
        el("p", { text: "The first CTX tool call may wait for approval under App permissions." })));
      announce(name + " configured for CTX.");
    } catch (err) {
      customOut.replaceChildren(notice("error", "Could not write " + name + "'s settings", err.message));
    }
  } });
  const custom = el("section", { class: "panel custom-connect provider-custom" },
    el("div", { class: "custom-connect-copy" }, el("span", { class: "provider-icon", "aria-hidden": "true", text: "+" }), el("h3", { text: "Connect your app" }),
      el("p", { class: "small muted", text: "For an installed local app that supports MCP servers. Enter its MCP config file to write the CTX settings directly, or copy the prepared JSON. Browser based AI services cannot connect to CTX directly." }),
      el("div", { class: "field" }, el("label", { for: "custom-app-name", text: "App name" }), customName),
      el("div", { class: "field" }, el("label", { for: "custom-app-path", text: "MCP config file (optional)" }), customPath), customBuild),
    el("div", { class: "custom-connect-snippet" }, customSnippet, customCopy), customOut);
  root.append(sectionHead("Your app", "Add a local MCP compatible app using the same CTX connection settings"), custom,
    el("details", { class: "details-panel settings-section" }, el("summary", { text: "Manual VS Code setup" }), vscode));
  await refresh();
  if (current) customSnippet.replaceChildren(el("code", { text: current.generic_config }));

  /* step 3 */
  root.append(notice("info", "After connecting", el("p", { text: "Restart or reload the app's MCP connection, then allow CTX on its first tool call under App permissions. Only your AI app knows whether CTX tools are enabled in the current chat." }), el("a", { href: "#/apps", text: "Manage app permissions" })));
  return root;
};

views.status = async function () {
  const root = el("div", null, pageHead("System", "Status and troubleshooting", "Check CTX’s local database, MCP server, and app setup."));
  let s;
  try { s = await api("/api/status"); }
  catch (err) { root.append(notice("error", "Could not read the status", err.message)); return root; }
  const updateStatusLine = el("dd", { text: "Checking for updates…" });
  root.append(sectionHead("CTX on this computer", "Runtime and storage details"),
    el("section", { class: "panel" }, el("dl", { class: "facts facts-plain" },
      el("dt", { text: "Database" }), el("dd", null, el("span", { class: "mono", text: s.database_path }), el("div", { class: "small muted", text: "Chosen by " + s.database_path_source + "." })),
      el("dt", { text: "Database state" }), el("dd", { text: s.database_ready ? "Ready, " + fmtBytes(s.database_size_bytes) : "Problem: " + s.database_error }),
      el("dt", { text: "Saved text" }), el("dd", { text: plural(s.totals.conversation_count, "conversation") + ", " + plural(s.totals.passage_count, "passage") + ", " + plural(s.totals.project_count, "project") }),
      el("dt", { text: "Connection package" }), el("dd", { text: s.mcp_package_installed ? "Installed (mcp)" : "Not installed. Run: python -m pip install -e ." }),
      el("dt", { text: "Tools CTX offers" }), el("dd", { class: "mono", text: s.tools.join(", ") }),
      el("dt", { text: "Start command" }), el("dd", { class: "mono", text: s.server_command.join(" ") }),
      el("dt", { text: "Versions" }), el("dd", { text: "CTX " + s.version + ", Python " + s.python }),
      el("dt", { text: "Updates" }), updateStatusLine)));
  root.append(sectionHead("Connection checks", "Work through the checks in order"));
  const ws = el("input", { id: "st-ws", type: "text", placeholder: "C:\\CTX", autocomplete: "off", value: recall("workspace") });
  const cfgOut = el("div");
  const cfgBtn = el("button", { type: "button", class: "quiet", text: "Check settings file", onclick: async () => {
    remember("workspace", ws.value);
    try { await withBusy(cfgBtn, "Checking…", async () => { cfgOut.replaceChildren(renderConfigCheck(await api("/api/connect/check", { method: "POST", body: { workspace: ws.value } }))); }); }
    catch (err) { cfgOut.replaceChildren(notice("error", "The check could not run", err.message)); }
  } });
  const runOut = el("div");
  const runBtn = el("button", { type: "button", class: "quiet", text: "Run launch test", onclick: async () => {
    try { await withBusy(runBtn, "Testing…", async () => { runOut.replaceChildren(renderProbe(await api("/api/connect/probe", { method: "POST", body: {} }))); }); }
    catch (err) { runOut.replaceChildren(notice("error", "The test could not run", err.message)); }
  } });
  root.append(el("div", { class: "status-check-grid" },
    el("div", { class: "layer" }, el("h3", { text: "1. Server configured?" }), el("p", { text: "Does your VS Code workspace list CTX?" }),
      el("div", { class: "field" }, el("label", { for: "st-ws", text: "Workspace folder" }), ws), cfgBtn, cfgOut),
    el("div", { class: "layer" }, el("h3", { text: "2. Server running?" }), el("p", { text: "Can CTX start and list its tools? Any start-up error appears here." }), runBtn, runOut),
    el("div", { class: "layer" }, el("h3", { text: "3. Tools enabled in this chat?" }),
      el("p", { text: "CTX cannot see this. In your AI app's chat, open its tools list and check that the CTX tools (such as import_conversation, load_context, and search_context) are switched on. If they are missing, go back to checks 1 and 2." }))));
  getUpdateInfo(false).then((info) => {
    notifyUpdate(info);
    if (info.update_available) {
      updateStatusLine.replaceChildren("CTX " + info.current_version + " · ", el("strong", { text: "Version " + info.latest_version + " is available" }), " · ", el("a", { href: "#/advanced", text: "Update in Settings" }));
    } else if (info.error) {
      updateStatusLine.replaceChildren("CTX " + info.current_version + " · ", el("span", { class: "muted", text: "Update check unavailable · " }), el("a", { href: "#/advanced", text: "Open Settings" }));
    } else if (!info.configured) {
      updateStatusLine.replaceChildren("CTX " + info.current_version + " · ", el("span", { class: "muted", text: "No update is available" }));
    } else {
      updateStatusLine.replaceChildren("CTX " + info.current_version + " · ", el("span", { class: "muted", text: "Up to date" }));
    }
  }).catch(() => {
    updateStatusLine.replaceChildren("CTX " + s.version + " · ", el("span", { class: "muted", text: "Update status unavailable" }));
  });
  return root;
};

views.advanced = async function () {
  const root = el("div", null, pageHead("System", "Settings", "Manage where CTX stores your library and review optional settings."));
  let s;
  try { s = await api("/api/status"); } catch (err) { root.append(notice("error", "Could not read the settings", err.message)); return root; }
  const pathCopy = copyButton("Copy database path", () => s.database_path, true);
  root.append(sectionHead("Local library", "Storage currently used by CTX"),
    el("section", { class: "panel" },
      el("p", { class: "small muted", text: "Database file" }), el("pre", { text: s.database_path }), pathCopy,
      el("p", { class: "small muted", text: "Your saved chats and summaries stay in this SQLite file. Connected clients must use this same CTX installation." }),
      el("div", { class: "row" }, el("a", { class: "btn btn-secondary", href: "#/library", text: "Manage saved items" }), el("a", { href: "#/status", text: "View storage status" }))),
    sectionHead("Updates", "Keep the CTX app up to date"),
    buildUpdatePanel(s.version),
    el("div", { class: "grid-2" },
      el("section", { class: "panel" }, el("h2", { text: "Dashboard appearance" }),
        el("p", { text: "Choose the color theme for this browser." }),
        el("label", { class: "field" }, el("span", { text: "Theme" }), el("select", { id: "setting-theme" },
          el("option", { value: "light", text: "Light" }), el("option", { value: "dark", text: "Dark" })))),
      el("section", { class: "panel" }, el("h2", { text: "Saved conversation alerts" }),
        el("p", { text: "Show a dashboard notification when a new chat is saved." }),
        el("label", { class: "choice" }, el("input", { id: "setting-notifications", type: "checkbox" }), "Notify me about new saved conversations"))),
    el("div", { class: "grid-2" },
      el("section", { class: "panel" }, el("h2", { text: "Back up your library" }),
        el("p", { text: "To make a backup, stop CTX and copy the database file shown above to a safe location. Restart CTX after copying. Keep the backup private because it contains your saved conversations." }),
        el("p", { class: "small muted", text: "Restore by stopping CTX and replacing the database file with your backup." })),
      el("section", { class: "panel" }, el("h2", { text: "App access" }),
        el("p", { text: "Review which AI apps and CLI tools can read or save context. New clients wait for approval when they first call CTX." }),
        el("a", { class: "btn btn-secondary", href: "#/apps", text: "Review app permissions" }))),
    sectionHead("Change database location", "Optional · requires restarting CTX"),
    el("section", { class: "panel" },
      el("p", { text: "Set " + s.database_env_var + " to a full database file path before starting the dashboard and MCP server. Every connected client must use the same path." }),
      codeBlock("export " + s.database_env_var + "=\"/home/you/ctx.sqlite3\"  # Linux/macOS\n$env:" + s.database_env_var + " = \"D:\\CTX\\ctx.sqlite3\"  # PowerShell"),
      el("p", { class: "small muted", text: "Changing this variable does not move existing data. Copy the database while CTX is stopped, then point all CTX processes to the copied file." })),
    sectionHead("Optional proxy", "For apps that connect through an OpenAI-compatible endpoint"),
    el("details", { class: "details-panel settings-section" },
      el("summary", { text: "Show proxy setup" }),
      el("p", { text: "The proxy is optional. Without --inject-context, it forwards requests without adding saved CTX excerpts. With injection enabled, matching excerpts are sent to the upstream AI service." }),
      codeBlock("ctx-proxy --upstream https://api.openai.com --project my-app --inject-context"),
      el("p", { class: "small muted", text: "Review the upstream provider's privacy terms before enabling context injection." })));
  const theme = root.querySelector("#setting-theme");
  theme.value = recall("theme") || "light";
  theme.addEventListener("change", () => { remember("theme", theme.value); document.documentElement.dataset.theme = theme.value; });
  const notifications = root.querySelector("#setting-notifications");
  notifications.checked = recall("notifications") !== "off";
  notifications.addEventListener("change", () => { remember("notifications", notifications.checked ? "on" : "off"); });
  return root;
};

/* ---------- router ---------- */
async function render() {
  const hash = location.hash.replace(/^#\/?/, "");
  const [name, param] = hash.split("/");
  const key = name || "home";
  const fn = views[key];
  document.querySelectorAll("[data-route]").forEach((a) => {
    const on = a.dataset.route === key || (key === "library" && a.dataset.route === "library");
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  view.setAttribute("aria-busy", "true");
  let content;
  try {
    content = fn ? await fn(param) : el("div", null, el("h1", { text: "Page not found", tabindex: "-1" }), el("p", null, el("a", { href: "#/", text: "Go to the start page" })));
  } catch (err) {
    content = el("div", null, el("h1", { text: "Something went wrong", tabindex: "-1" }), notice("error", null, err.message));
  }
  view.replaceChildren(el("div", { class: "page-content" }, content));
  view.removeAttribute("aria-busy");
  const heading = view.querySelector("h1");
  const currentPage = document.getElementById("current-page");
  if (currentPage && heading) currentPage.textContent = heading.textContent;
  document.title = (heading ? heading.textContent + " · " : "") + "CTX Memory";
  window.scrollTo(0, 0);
  // Move focus to the page heading when the person navigates, but not on first load,
  // so the first Tab press still reaches the "Skip to main content" link and the menu.
  if (heading && !firstRender) heading.focus({ preventScroll: true });
  firstRender = false;
}
let firstRender = true;
window.addEventListener("hashchange", render);
document.documentElement.dataset.theme = recall("theme") || "light";
render();

/* ---------- updates ---------- */
let updateState = null;

async function getUpdateInfo(refresh) {
  return api("/api/update" + (refresh ? "?refresh=1" : ""));
}

function notifyUpdate(info) {
  if (!info || !info.update_available || !info.latest_version) return;
  updateState = info;
  const id = "update-" + info.latest_version;
  if (readNotifications().some((item) => item.id === id)) return;
  addNotification({
    id,
    type: "update",
    title: "CTX " + info.latest_version + " is available",
    body: "A new version has been released. Open Settings to install it from the dashboard.",
    href: "#/advanced",
  });
  showToast("Update available", "CTX " + info.latest_version + " is ready. You can install it from Settings.", [
    el("a", { class: "btn btn-secondary", href: "#/advanced", text: "Open settings" }),
  ]);
}

async function checkForUpdates(force) {
  try {
    const info = await getUpdateInfo(force);
    notifyUpdate(info);
    return info;
  } catch (err) {
    return null;
  }
}

async function waitForRestart(version) {
  for (let i = 0; i < 45; i += 1) {
    await new Promise((resolve) => window.setTimeout(resolve, 1000));
    try {
      const status = await api("/api/status");
      if (status.version === version) { window.location.reload(); return; }
    } catch (err) { /* the app is replacing itself */ }
  }
  announce("CTX did not finish restarting. Reload the dashboard when it is ready.");
}

function updateErrorMessage(err) {
  const message = (err && err.message) || "";
  if ((err && err.status === 404) || /unknown address|page not found/i.test(message)) {
    return "The dashboard is still running an older update service. Restart CTX, then try again.";
  }
  if (/failed to fetch|networkerror|could not reach/i.test(message)) {
    return "CTX could not reach the update server. Check your internet connection, then try again.";
  }
  return message || "CTX could not check for updates right now. Try again in a moment.";
}

function buildUpdatePanel(currentVersion) {
  const out = el("div", { class: "update-result", "aria-live": "polite", hidden: true });
  const checkBtn = el("button", { type: "button", class: "quiet", text: "Check for updates" });
  const installBtn = el("button", { type: "button", text: "Install latest version", hidden: true });

  function showResult(state, title, detail) {
    out.dataset.state = state;
    out.replaceChildren(el("strong", { text: title }), detail ? el("span", { text: detail }) : null);
    out.hidden = false;
  }

  function renderInfo(info) {
    updateState = info;
    if (info.update_available) {
      let detail = "You have CTX " + info.current_version + " installed.";
      if (info.can_install) detail += " Install the latest version from this page; CTX downloads it, verifies the checksum, and restarts.";
      if (!info.can_install && info.install_reason) detail += " " + info.install_reason;
      showResult("available", "CTX " + info.latest_version + " is available.", detail);
      if (info.release_notes) out.append(el("pre", { class: "update-notes", text: info.release_notes }));
    } else if (info.error) {
      showResult("error", "Could not check for updates.", updateErrorMessage({ message: info.error }));
    } else {
      showResult("ok", "No update is available.", "You have the current version installed: CTX " + info.current_version + ".");
    }
    installBtn.hidden = !(info.update_available && info.can_install);
    installBtn.disabled = false;
    installBtn.textContent = "Install latest version";
  }

  async function refresh(force) {
    checkBtn.disabled = true;
    checkBtn.textContent = "Checking…";
    out.hidden = true;
    installBtn.hidden = true;
    try {
      const info = await getUpdateInfo(force);
      notifyUpdate(info);
      renderInfo(info);
    } catch (err) {
      installBtn.hidden = true;
      showResult("error", "Could not check for updates.", updateErrorMessage(err));
    } finally {
      checkBtn.disabled = false;
      checkBtn.textContent = "Check for updates";
    }
  }

  installBtn.addEventListener("click", async () => {
    const latest = updateState && updateState.latest_version;
    if (!latest) return;
    if (!window.confirm("Download and install CTX " + latest + "? CTX will restart after installing.")) return;
    installBtn.disabled = true;
    installBtn.textContent = "Updating…";
    try {
      const result = await api("/api/update/apply", { method: "POST", body: {} });
      showResult("available", "Installing CTX " + result.latest_version + ".", "CTX is restarting. This page reloads automatically when the new version is ready.");
      installBtn.hidden = true;
      waitForRestart(result.latest_version);
    } catch (err) {
      installBtn.disabled = false;
      installBtn.textContent = "Install latest version";
      showResult("error", "Update did not start.", updateErrorMessage(err));
    }
  });

  checkBtn.addEventListener("click", () => refresh(true));
  return el("section", { class: "panel update-panel" },
    el("h2", { text: "App updates" }),
    el("p", { text: "Current app version: CTX " + currentVersion + ". Click Check for updates to see whether a newer version is available and install it here." }),
    el("div", { class: "row update-actions" }, checkBtn, out, installBtn));
}

/* ---------- notifications ---------- */
const savedNotice = document.getElementById("saved-notification");
const noticeDot = document.getElementById("notification-dot");
const notificationToggle = document.getElementById("notification-toggle");
const notificationPanel = document.getElementById("notification-panel");
const NOTIFICATIONS_KEY = "notifications.v1";
let knownSavedIds = null;
let toastTimer = null;

function readNotifications() {
  try {
    const raw = recall(NOTIFICATIONS_KEY);
    const items = raw ? JSON.parse(raw) : [];
    return Array.isArray(items) ? items.filter((item) => item && typeof item === "object") : [];
  } catch (err) { return []; }
}
function writeNotifications(items) {
  remember(NOTIFICATIONS_KEY, JSON.stringify(items.slice(0, 50)));
}
function refreshNotificationDot() {
  const unread = readNotifications().filter((item) => !item.read).length;
  noticeDot.hidden = unread === 0;
  notificationToggle.setAttribute("aria-label", unread ? "Notifications (" + unread + " unread)" : "Notifications");
}
function updateNotificationDot() {
  refreshNotificationDot();
  if (!notificationPanel.hidden) renderNotificationPanel();
}
function addNotification(entry) {
  const items = readNotifications();
  if (entry.id) {
    const existing = items.find((item) => item.id === entry.id);
    if (existing) return existing;
  }
  const item = {
    id: entry.id || String(Date.now()) + "-" + Math.random().toString(36).slice(2, 8),
    type: entry.type || "info",
    title: entry.title || "",
    body: entry.body || "",
    href: entry.href || "#/",
    at: entry.at || new Date().toISOString(),
    read: false,
  };
  items.unshift(item);
  writeNotifications(items);
  updateNotificationDot();
  return item;
}
function removeNotification(id) {
  writeNotifications(readNotifications().filter((item) => item.id !== id));
  updateNotificationDot();
}
function hideToast() {
  savedNotice.hidden = true;
  if (toastTimer) { window.clearTimeout(toastTimer); toastTimer = null; }
}
function showToast(title, body, actions) {
  const head = el("div", { class: "saved-notice-head" },
    el("strong", { text: title }),
    el("button", { type: "button", class: "quiet", text: "Dismiss", onclick: hideToast }));
  savedNotice.replaceChildren(head,
    body ? el("p", { text: body }) : null,
    actions && actions.length ? el("div", { class: "row" }, actions) : null);
  savedNotice.hidden = false;
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(hideToast, 5000);
}
function closeNotificationPanel() {
  notificationPanel.hidden = true;
  notificationToggle.setAttribute("aria-expanded", "false");
}
function renderNotificationPanel() {
  const items = readNotifications();
  if (items.some((item) => !item.read)) {
    items.forEach((item) => { item.read = true; });
    writeNotifications(items);
    refreshNotificationDot();
  }
  const clear = el("button", { type: "button", class: "quiet", text: "Clear all", onclick: () => {
    writeNotifications([]);
    refreshNotificationDot();
    renderNotificationPanel();
  } });
  const head = el("div", { class: "notification-head" },
    el("h2", { text: "Notifications" }),
    items.length ? clear : null);
  if (!items.length) {
    notificationPanel.replaceChildren(head, el("p", { class: "notification-empty", text: "No notifications yet. Saved conversations and CTX updates appear here." }));
    return;
  }
  const list = el("ul", { class: "notification-list" }, items.map((item) => {
    const mark = item.type === "update" ? "↑" : item.type === "saved" ? "✓" : "i";
    return el("li", null, el("a", {
      class: "notification-item" + (item.read ? "" : " unread"),
      "data-type": item.type,
      href: item.href || "#/",
      onclick: () => { closeNotificationPanel(); },
    },
      el("span", { class: "notification-mark", "aria-hidden": "true", text: mark }),
      el("span", { class: "notification-copy" },
        el("strong", { text: item.title }),
        item.body ? el("span", { text: item.body }) : null,
        el("span", { class: "notification-time", text: timeAgo(item.at) }))));
  }));
  notificationPanel.replaceChildren(head, list);
}
notificationToggle.addEventListener("click", () => {
  const open = notificationPanel.hidden;
  if (!open) { closeNotificationPanel(); return; }
  notificationPanel.hidden = false;
  notificationToggle.setAttribute("aria-expanded", "true");
  renderNotificationPanel();
});
document.addEventListener("click", (event) => {
  if (notificationPanel.hidden) return;
  if (notificationPanel.contains(event.target) || notificationToggle.contains(event.target)) return;
  closeNotificationPanel();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !notificationPanel.hidden) {
    closeNotificationPanel();
    notificationToggle.focus();
  }
});

/* ---------- saved conversation polling ---------- */
function showSavedNotice(item) {
  if (recall("notifications") === "off") return;
  addNotification({
    id: "saved-" + item.record_id,
    type: "saved",
    title: "Conversation saved · " + timeAgo(item.updated_at),
    body: item.title + " · " + item.source + " · " + item.project_id,
    href: "#/library/" + item.record_id,
    at: item.updated_at,
  });
  const open = el("a", { class: "btn btn-secondary", href: "#/library/" + item.record_id, text: "Open" });
  const copy = el("button", { type: "button", class: "quiet", text: "Copy saved text", onclick: async () => {
    try {
      const data = await api("/api/conversations/" + item.record_id);
      await copyText(data.conversation.messages.map((m) => m.content).join("\n\n"));
      announce("Saved conversation copied.");
    } catch (err) { announce("Could not copy the saved conversation."); }
  } });
  const remove = el("button", { type: "button", class: "danger", text: "Delete", onclick: async () => {
    if (!window.confirm("Delete this saved conversation? This cannot be undone.")) return;
    try {
      await api("/api/conversations/" + item.record_id, { method: "DELETE" });
      removeNotification("saved-" + item.record_id);
      hideToast();
      announce("Saved conversation deleted.");
    } catch (err) { announce("Could not delete the saved conversation."); }
  } });
  showToast("Conversation saved · " + timeAgo(item.updated_at), item.title + " · " + item.source + " · " + item.project_id, [open, copy, remove]);
}
async function checkForSavedConversations() {
  try {
    const items = (await api("/api/conversations")).conversations;
    const ids = new Set(items.map((item) => item.record_id));
    if (knownSavedIds) {
      const latest = items.find((item) => !knownSavedIds.has(item.record_id));
      if (latest) showSavedNotice(latest);
    }
    knownSavedIds = ids;
  } catch (err) { /* dashboard may still be starting */ }
}
refreshNotificationDot();
checkForSavedConversations();
window.setInterval(checkForSavedConversations, 5000);
checkForUpdates(false);
window.setInterval(() => checkForUpdates(false), 30 * 60 * 1000);
