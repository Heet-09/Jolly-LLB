// frontend/script.js
const API = "";
const MAX_DOCS = 3;

const TOKEN = localStorage.getItem("token");
const USERNAME = localStorage.getItem("username") || "";

if (!TOKEN) window.location.replace("/login");

/* ---------------------------------------------------------
   State
--------------------------------------------------------- */
let docs = [];                       // server documents
let uploads = [];                    // in-flight / failed local uploads
let conversations = [];              // cached conversation list
let selected = new Set();            // selected document ids (new chats)
let activeId = null;                 // active conversation id
let manageMode = false;              // bulk-delete selection mode
let bulk = new Set();                // document ids ticked for deletion
let bulkArmed = false;               // first click of the two-step bulk confirm
let activeDocIds = [];               // documents tied to the active conversation
let activeDocNames = {};             // id -> filename for the active conversation
let lastQuestion = "";
let controller = null;               // AbortController of the streaming request
let streaming = false;
let openSeq = 0;                     // guards against stale conversation loads
let pollTimer = null;
const autoSelectIds = new Set();     // docs uploaded this session, selected once ready
const prevStatus = new Map();


/* ---------------------------------------------------------
   DOM
--------------------------------------------------------- */
const $ = id => document.getElementById(id);
const chat = $("chatContainer");
const chatInner = document.createElement("div");
chatInner.className = "chat-inner";
chat.appendChild(chatInner);

const input = $("question");
const sendBtn = $("sendBtn");
const hintEl = $("hint");

/* ---------------------------------------------------------
   Small helpers
--------------------------------------------------------- */
const SVG_NS = "http://www.w3.org/2000/svg";
function icon(name, cls = "icon-sm") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", cls);
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.appendChild(use);
  return svg;
}

function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children) if (c) el.append(c);
  return el;
}

function toast(message, kind = "info", ms = 4000) {
  const t = h("div", { class: `toast ${kind}`, text: message });
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), ms);
}

let hintTimer = null;
function setHint(text, warn = false, ms = 5000) {
  hintEl.textContent = text;
  hintEl.className = warn ? "hint warn" : "hint";
  clearTimeout(hintTimer);
  if (text && ms) hintTimer = setTimeout(() => (hintEl.textContent = ""), ms);
}

function errMsg(err, fallback) {
  if (err && typeof err.detail === "string") return err.detail;
  if (err && typeof err.message === "string") return err.message;
  return fallback;
}

function isMobile() { return window.matchMedia("(max-width: 860px)").matches; }

/* ---------------------------------------------------------
   API wrapper (JWT + auto logout on 401)
--------------------------------------------------------- */
async function api(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    ...options,
    headers: { Authorization: `Bearer ${TOKEN}`, ...(options.headers || {}) },
  });
  if (res.status === 401) {
    logout();
    throw new Error("Session expired");
  }
  return res;
}

function logout() {
  ["token", "user_id", "username"].forEach(k => localStorage.removeItem(k));
  window.location.href = "/login";
}

/* ---------------------------------------------------------
   Markdown (small + safe: everything is escaped first)
--------------------------------------------------------- */
function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function inlineMd(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  // Bold may contain single-asterisk italics (e.g. **1. Example – *Case name* (Court)**),
  // so allow any text up to the closing ** instead of forbidding every "*".
  s = s.replace(/\*\*(?=\S)(.+?)(?<=\S)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\s][^*]*)\*(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

function renderMarkdown(src) {
  const lines = esc(src).split("\n");
  const out = [];
  let i = 0;
  const isBlockStart = l =>
    /^\s*(```|#{1,4}\s|[-*+]\s|\d+[.)]\s|&gt;\s?|---+\s*$|\|)/.test(l);
  const cells = l => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim());
  const isSep = l => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(l) && l.includes("-");

  while (i < lines.length) {
    const line = lines[i];

    if (/^\s*```/.test(line)) {                       // fenced code (may be unclosed while streaming)
      const code = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i++;
      out.push(`<pre><code>${code.join("\n")}</code></pre>`);
    } else if (/^\s*\|/.test(line) && i + 1 < lines.length && isSep(lines[i + 1])) {   // table
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push(`<div class="table-wrap"><table><thead><tr>${head.map(c => `<th>${inlineMd(c)}</th>`).join("")}</tr></thead>` +
        `<tbody>${rows.map(r => `<tr>${head.map((_, k) => `<td>${inlineMd(r[k] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
    } else if (/^\s*$/.test(line)) {
      i++;
    } else if (/^#{1,4}\s/.test(line)) {
      const level = line.match(/^#+/)[0].length;
      out.push(`<h${level}>${inlineMd(line.replace(/^#+\s+/, ""))}</h${level}>`);
      i++;
    } else if (/^---+\s*$/.test(line)) {
      out.push("<hr>");
      i++;
    } else if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const re = ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/;
      const items = [];
      while (i < lines.length && re.test(lines[i])) items.push(inlineMd(lines[i++].replace(re, "")));
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.map(x => `<li>${x}</li>`).join("")}</${tag}>`);
    } else if (/^&gt;\s?/.test(line)) {
      const q = [];
      while (i < lines.length && /^&gt;\s?/.test(lines[i])) q.push(inlineMd(lines[i++].replace(/^&gt;\s?/, "")));
      out.push(`<blockquote>${q.join("<br>")}</blockquote>`);
    } else {
      const p = [line];
      i++;
      while (i < lines.length && !/^\s*$/.test(lines[i]) && !isBlockStart(lines[i])) p.push(lines[i++]);
      out.push(`<p>${p.map(inlineMd).join("<br>")}</p>`);
    }
  }
  return out.join("");
}

/* ---------------------------------------------------------
   Chat rendering
--------------------------------------------------------- */
function nearBottom() {
  return chat.scrollHeight - chat.scrollTop - chat.clientHeight < 90;
}
function scrollToBottom() { chat.scrollTop = chat.scrollHeight; }

function clearChat() { chatInner.innerHTML = ""; }

function showEmptyState() {
  clearChat();
  const hasReady = docs.some(d => d.status === "ready");
  const wrap = h("div", { class: "empty-state", id: "emptyState", "data-ready": String(hasReady) },
    h("img", { class: "mascot", src: "mascot.svg", alt: "Briefly the owl", width: "96", height: "96" }),
    h("h2", { text: "Hello, counsel. I’m Briefly." }),
    h("p", {
      text: hasReady
        ? "Select up to 3 case documents in the sidebar, then ask me about clauses, parties, dates and obligations."
        : "Upload a contract, filing or other PDF and I’ll read it with you. My answers come only from your documents, with page references.",
    }),
    h("div", { class: "steps" },
      h("span", { text: "1 · Upload documents" }),
      h("span", { text: "2 · Select (up to 3)" }),
      h("span", { text: "3 · Ask & review citations" })),
  );

  if (hasReady) {
    const chips = h("div", { class: "prompt-chips" });
    [
      "Summarize the key obligations of each party",
      "Identify the termination, notice and renewal provisions",
      "List the defined terms, important dates and monetary amounts",
      "Flag any ambiguous, one-sided or unusual clauses",
    ].forEach(p => chips.appendChild(
      h("button", { class: "prompt-chip", type: "button", text: p, onclick: () => {
        input.value = p;
        autosize();
        updateComposer();
        send(p);
      } })));
    wrap.appendChild(chips);
  }
  chatInner.appendChild(wrap);
}

function removeEmptyState() {
  const e = $("emptyState");
  if (e) e.remove();
}

function copyText(text, btn) {
  const done = () => {
    btn.replaceChildren(icon("check"));
    setTimeout(() => btn.replaceChildren(icon("copy")), 1500);
  };
  if (navigator.clipboard) {
    navigator.clipboard.writeText(text).then(done, () => toast("Couldn't copy to clipboard", "error"));
  } else {
    toast("Copy isn't available in this browser", "error");
  }
}

function setSources(row, sources) {
  row.querySelector(".sources")?.remove();
  if (!sources || !sources.length) return;
  const box = h("div", { class: "sources", "aria-label": "Sources" }, h("span", { class: "sources-label", text: "Cited from" }));
  for (const src of sources) {
    const label = src.page ? `${src.document}, p. ${src.page}` : src.document; // tooltip
    box.appendChild(h("span", { class: "source-chip", title: label },
      h("span", { class: "src-name", text: src.document }),
      src.page ? h("span", { class: "src-page", text: `, p. ${src.page}` }) : null));
  }
  row.querySelector(".message").after(box);
}

function parseSources(header) {
  if (!header) return [];
  try {
    const data = JSON.parse(header);
    return Array.isArray(data) ? data : [];
  } catch { return []; }
}

function owlAvatar(thinking = false) {
  return h("img", { class: `owl${thinking ? " thinking" : ""}`, src: "mascot.svg", alt: "", width: "40", height: "40" });
}

function addMessage(role, text, { actions = true, sources = [] } = {}) {
  removeEmptyState();
  const stick = role === "user" || nearBottom();
  if (role === "user") lastQuestion = text;

  const bubble = h("div", { class: `message ${role}` });
  if (role === "assistant") {
    bubble.classList.add("md");
    bubble.innerHTML = renderMarkdown(text);
  } else {
    bubble.textContent = text;
  }
  const row = h("div", { class: `message-row ${role}` }, role === "assistant" ? owlAvatar() : null, bubble);
  chatInner.appendChild(row);
  if (role === "assistant") setSources(row, sources);
  if (role === "assistant" && actions) attachActions(row, () => text);
  if (stick) scrollToBottom();
  return { row, bubble };
}

function attachActions(row, getText) {
  row.querySelector(".message-actions")?.remove();
  const copyBtn = h("button", { class: "icon-btn", type: "button", "aria-label": "Copy answer", title: "Copy" }, icon("copy"));
  copyBtn.addEventListener("click", () => copyText(getText(), copyBtn));
  const regen = h("button", { class: "icon-btn regen", type: "button", "aria-label": "Regenerate answer", title: "Regenerate",
    onclick: () => { if (lastQuestion) send(lastQuestion, { regenerate: true }); } }, icon("refresh"));
  row.appendChild(h("div", { class: "message-actions" }, copyBtn, regen));
}

function addLoadingRow() {
  removeEmptyState();
  const bubble = h("div", { class: "message assistant loading", "aria-label": "Assistant is typing" },
    h("span", { class: "dots" }, h("span"), h("span"), h("span")));
  const row = h("div", { class: "message-row assistant" }, owlAvatar(true), bubble);
  chatInner.appendChild(row);
  scrollToBottom();
  return { row, bubble };
}

function showErrorRow(row, bubble, message) {
  bubble.className = "message assistant error";
  bubble.textContent = message;
  row.querySelector(".message-actions")?.remove();
  const retry = h("button", { class: "btn retry-btn", type: "button", onclick: () => send(lastQuestion, { regenerate: true }) },
    icon("refresh"), " Retry");
  row.appendChild(h("div", { class: "message-actions", style: "opacity:1" }, retry));
}

/* ---------------------------------------------------------
   Sending a question (streaming)
--------------------------------------------------------- */
function currentDocIds() {
  return activeId ? activeDocIds : [...selected];
}

function setStreaming(on) {
  streaming = on;
  sendBtn.classList.toggle("stop", on);
  document.querySelector(".composer")?.classList.toggle("busy", on);
  sendBtn.setAttribute("aria-label", on ? "Stop generating" : "Send message");
  sendBtn.replaceChildren(icon(on ? "stop" : "send", "icon"));
  updateComposer();
}

async function send(text, { regenerate = false } = {}) {
  if (streaming) return;
  const question = (text || "").trim();
  if (!question) return;

  const ids = currentDocIds();
  if (ids.length === 0) {
    setHint("Select at least one ready document in the sidebar first.", true);
    if (isMobile()) toggleSidebar(true);
    return;
  }

  if (regenerate) {
    const rows = chatInner.querySelectorAll(".message-row.assistant");
    const last = rows[rows.length - 1];
    if (last && last === chatInner.lastElementChild) last.remove();
  } else {
    addMessage("user", question);
    input.value = "";
    autosize();
  }
  lastQuestion = question;

  const { row, bubble } = addLoadingRow();
  controller = new AbortController();
  setStreaming(true);

  let full = "";
  let sources = [];
  let isNew = false;
  let pending = false;
  const paint = () => {
    pending = false;
    const stick = nearBottom();
    bubble.innerHTML = renderMarkdown(full);
    if (stick) scrollToBottom();
  };

  try {
    const res = await api("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_ids: ids, question, conversation_id: activeId }),
      signal: controller.signal,
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showErrorRow(row, bubble, errMsg(err, "Something went wrong. Please try again."));
      return;
    }

    sources = parseSources(res.headers.get("X-Sources"));
    const header = res.headers.get("X-Conversation-Id");
    if (header && !activeId) {
      isNew = true;
      activeId = parseInt(header, 10);
      activeDocIds = ids;
      activeDocNames = Object.fromEntries(ids.map(id => [id, docName(id)]));
      renderDocs();
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let first = true;
    bubble.classList.add("md");

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (first) {
        bubble.classList.remove("loading");
        bubble.removeAttribute("aria-label");
        bubble.classList.add("streaming-cursor");
        first = false;
      }
      full += decoder.decode(value, { stream: true });
      if (!pending) { pending = true; requestAnimationFrame(paint); }
    }
    full += decoder.decode();
    paint();
    if (!full.trim()) showErrorRow(row, bubble, "The assistant returned an empty answer.");
  } catch (e) {
    if (e.name === "AbortError") {
      if (!full) row.remove();
    } else if (!full) {
      showErrorRow(row, bubble, "Connection problem — the answer didn't arrive.");
    } else {
      toast("The connection dropped before the answer finished.", "error");
    }
  } finally {
    bubble.classList.remove("streaming-cursor");
    row.querySelector(".owl")?.classList.remove("thinking");
    if (full && !bubble.classList.contains("error")) {
      bubble.classList.remove("loading");
      setSources(row, sources);
      attachActions(row, () => full);
    }
    controller = null;
    setStreaming(false);
    if (isNew) loadConversations();
    input.focus();
  }
}

/* ---------------------------------------------------------
   Documents panel
--------------------------------------------------------- */
function docName(id) {
  return docs.find(d => d.id === id)?.filename || activeDocNames[id] || "Document";
}

function isPending(d) { return d.status !== "ready" && d.status !== "failed"; }

async function loadDocuments() {
  try {
    const res = await api("/documents");
    if (!res.ok) throw new Error("load failed");
    docs = await res.json();
  } catch (e) {
    if (e.message !== "Session expired") toast("Couldn't load your documents.", "error");
    return docs;
  }

  for (const d of docs) {
    const before = prevStatus.get(d.id);
    if (before && before !== d.status) {
      if (d.status === "ready") {
        toast(`"${d.filename}" is ready`, "success");
        if (autoSelectIds.has(d.id) && !activeId && selected.size < MAX_DOCS) selected.add(d.id);
      } else if (d.status === "failed") {
        toast(`Couldn't process "${d.filename}"`, "error");
      }
    }
    if (d.status === "ready" || d.status === "failed") autoSelectIds.delete(d.id);
    prevStatus.set(d.id, d.status);
  }
  // drop selections that no longer exist / aren't ready
  selected = new Set([...selected].filter(id => docs.some(d => d.id === id && d.status === "ready")));

  renderDocs();
  ensurePolling();
  const es = $("emptyState");
  if (es && es.dataset.ready !== String(docs.some(d => d.status === "ready"))) showEmptyState();
  return docs;
}

function ensurePolling() {
  const need = docs.some(isPending);
  if (need && !pollTimer) pollTimer = setInterval(loadDocuments, 2000);
  if (!need && pollTimer) { clearInterval(pollTimer); pollTimer = null; }
}

function renderDocs() {
  const list = $("docsList");
  const focusedId = document.activeElement?.dataset?.docId;
  list.replaceChildren();

  const locked = !!activeId;
  $("lockNote").hidden = !locked;
  const full = !locked && selected.size >= MAX_DOCS;

  for (const u of uploads) {
    const sub = u.state === "failed"
      ? h("span", { class: "doc-sub error", text: u.error })
      : h("span", { class: "doc-sub", text: "Uploading…" });
    const right = u.state === "failed"
      ? h("button", { class: "btn retry-btn", type: "button", onclick: () => retryUpload(u) }, "Retry")
      : h("span", { class: "badge" }, h("span", { class: "spinner" }), "Uploading");
    const dismiss = u.state === "failed"
      ? h("button", { class: "icon-btn", type: "button", "aria-label": `Dismiss ${u.name}`, style: "width:24px;height:24px",
          onclick: () => { uploads = uploads.filter(x => x !== u); renderDocs(); } }, icon("x"))
      : null;
    list.appendChild(h("div", { class: "doc-row" },
      h("div", { style: "flex:1;min-width:0;display:flex;flex-direction:column" },
        h("span", { class: "name", text: u.name, style: "overflow:hidden;text-overflow:ellipsis;white-space:nowrap" }), sub),
      right, dismiss));
  }

  for (const d of docs) {
    const ready = d.status === "ready";
    const deletable = d.status === "ready" || d.status === "failed";
    const checked = manageMode ? bulk.has(d.id) : (locked ? activeDocIds.includes(d.id) : selected.has(d.id));
    const disabled = manageMode ? !deletable : (!ready || locked || (full && !checked));
    const cid = `doc-${d.id}`;

    const cb = h("input", { type: "checkbox", id: cid, "data-doc-id": d.id });
    cb.checked = checked;
    cb.disabled = disabled;
    cb.addEventListener("change", () => {
      if (manageMode) {
        if (cb.checked) bulk.add(d.id); else bulk.delete(d.id);
        bulkArmed = false;
      } else if (cb.checked) selected.add(d.id); else selected.delete(d.id);
      renderDocs();
      updateComposer();
    });

    let badge = null, sub = null;
    if (d.status === "failed") {
      badge = h("span", { class: "badge failed", text: "Failed" });
      sub = h("span", { class: "doc-sub error", text: d.error || "Couldn't process this PDF" });
    } else if (!ready) {
      badge = h("span", { class: "badge" }, h("span", { class: "spinner" }), "Processing");
      sub = h("span", { class: "doc-sub", text: "Indexing — usually under a minute" });
    }

    // Can't delete while indexing (the server refuses too); ready and failed are fine.
    const del = (deletable && !manageMode)
      ? h("button", { class: "icon-btn row-btn", type: "button",
          "aria-label": `Delete ${d.filename}`, title: "Delete document" }, icon("trash"))
      : null;
    del?.addEventListener("click", e => { e.stopPropagation(); confirmDeleteDocument(d, del); });

    list.appendChild(h("div", { class: `doc-row${disabled && !checked ? " disabled" : ""}` },
      cb,
      h("label", { for: cid },
        h("span", { class: "name", text: d.filename, title: d.filename }), sub),
      badge, del));
  }

  if (!uploads.length && !docs.length) {
    list.appendChild(h("div", { class: "empty-note", text: "No documents yet." }));
  }

  renderDocsToolbar();
  if (focusedId) list.querySelector(`[data-doc-id="${CSS.escape(focusedId)}"]`)?.focus();
  updateComposer();
}

function renderDocsToolbar() {
  const bar = $("docsToolbar");
  bar.replaceChildren();
  bar.hidden = !docs.length;
  if (!docs.length) { manageMode = false; bulk.clear(); return; }

  if (!manageMode) {
    bar.appendChild(h("button", { class: "link-btn", type: "button", onclick: () => {
      manageMode = true; bulk.clear(); bulkArmed = false; renderDocs();
    } }, "Select to delete"));
    return;
  }

  const deletableIds = docs.filter(d => d.status === "ready" || d.status === "failed").map(d => d.id);
  const allOn = deletableIds.length > 0 && deletableIds.every(id => bulk.has(id));
  bar.appendChild(h("button", { class: "link-btn", type: "button", onclick: () => {
    if (allOn) bulk.clear(); else deletableIds.forEach(id => bulk.add(id));
    bulkArmed = false; renderDocs();
  } }, allOn ? "Clear" : "Select all"));

  const n = bulk.size;
  const del = h("button", { class: `btn danger-btn${bulkArmed ? " armed" : ""}`, type: "button",
    disabled: n === 0, onclick: () => confirmBulkDelete() },
    n === 0 ? "Delete" : bulkArmed ? `Confirm: delete ${n}` : `Delete ${n}`);
  bar.appendChild(del);
  bar.appendChild(h("button", { class: "link-btn", type: "button", onclick: exitManageMode }, "Cancel"));
}

function exitManageMode() {
  manageMode = false; bulk.clear(); bulkArmed = false; renderDocs();
}

// Two-step: first click arms the button, a second within 4s deletes.
function confirmBulkDelete() {
  if (!bulk.size) return;
  if (!bulkArmed) {
    bulkArmed = true;
    renderDocs();
    setTimeout(() => { if (bulkArmed) { bulkArmed = false; renderDocs(); } }, 4000);
    return;
  }
  bulkDelete();
}

async function bulkDelete() {
  const ids = [...bulk];
  bulkArmed = false;
  let result;
  try {
    const res = await api("/documents/bulk-delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    if (!res.ok) throw new Error("bulk delete failed");
    result = await res.json();
  } catch (e) {
    if (e.message !== "Session expired") toast("Couldn't delete the selected documents.", "error");
    renderDocs();
    return;
  }
  const gone = new Set(result.deleted);
  for (const id of gone) { selected.delete(id); autoSelectIds.delete(id); }
  activeDocIds = activeDocIds.filter(id => !gone.has(id));
  docs = docs.filter(d => !gone.has(d.id));
  // Keep skipped ones ticked so the user can see what is left; drop anything that no longer exists.
  bulk = new Set(result.skipped.map(s => s.id).filter(id => docs.some(d => d.id === id)));
  if (!bulk.size) manageMode = false;
  renderDocs();
  if (gone.size) toast(`${gone.size} document${gone.size === 1 ? "" : "s"} deleted`);
  if (result.skipped.length) {
    toast(`${result.skipped.length} couldn't be deleted: ${result.skipped[0].reason}`, "error", 6000);
  }
}

// Two-step delete, like matters: first click arms the button, second (within 3s) deletes.
function confirmDeleteDocument(d, btn) {
  if (btn.dataset.armed) { deleteDocument(d); return; }
  btn.dataset.armed = "1";
  btn.classList.add("armed");
  btn.replaceChildren(h("span", { text: "Delete?" }));
  btn.style.width = "auto";
  btn.style.padding = "0 8px";
  setTimeout(() => { if (btn.isConnected && btn.dataset.armed) renderDocs(); }, 3000);
}

async function deleteDocument(d) {
  try {
    const res = await api(`/documents/${d.id}`, { method: "DELETE" });
    if (res.status === 409) {
      const err = await res.json().catch(() => ({}));
      toast(errMsg(err, "This document is still processing."), "error");
      renderDocs();
      return;
    }
    if (!res.ok && res.status !== 404) throw new Error("delete failed");
  } catch (e) {
    if (e.message !== "Session expired") toast("Couldn't delete this document.", "error");
    renderDocs();
    return;
  }
  selected.delete(d.id);
  autoSelectIds.delete(d.id);
  activeDocIds = activeDocIds.filter(id => id !== d.id);
  docs = docs.filter(x => x.id !== d.id);
  renderDocs();
  toast(`"${d.filename}" deleted`);
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  for (const file of files) {
    if (!/\.pdf$/i.test(file.name)) {
      toast(`"${file.name}" isn't a PDF`, "error");
      continue;
    }
    const entry = { name: file.name, file, state: "uploading", error: "" };
    uploads.push(entry);
    renderDocs();
    doUpload(entry);
  }
  $("pdfUpload").value = "";
}

function retryUpload(entry) {
  entry.state = "uploading";
  entry.error = "";
  renderDocs();
  doUpload(entry);
}

async function doUpload(entry) {
  const fd = new FormData();
  fd.append("file", entry.file);
  try {
    const res = await api("/upload", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      entry.state = "failed";
      entry.error = errMsg(err, `Upload failed (${res.status})`);
      renderDocs();
      return;
    }
    const doc = await res.json();
    autoSelectIds.add(doc.id);
    uploads = uploads.filter(u => u !== entry);
    if (activeId) toast(`"${doc.filename}" uploaded — start a new matter to use it.`);
    await loadDocuments();
  } catch (e) {
    if (e.message === "Session expired") return;
    entry.state = "failed";
    entry.error = "Network error";
    renderDocs();
  }
}

/* ---------------------------------------------------------
   Composer (chips, counter, send state)
--------------------------------------------------------- */
function autosize() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

function updateComposer() {
  const locked = !!activeId;
  const ids = currentDocIds();

  const counter = $("selCounter");
  counter.textContent = manageMode ? `${bulk.size} to delete`
    : locked ? `${ids.length} in this matter` : `${selected.size}/${MAX_DOCS} selected`;
  counter.classList.toggle("full", !manageMode && !locked && selected.size >= MAX_DOCS);

  const chips = $("chips");
  chips.replaceChildren();
  for (const id of ids) {
    const chip = h("div", { class: `chip${locked ? " locked" : ""}` }, h("span", { text: docName(id), title: docName(id) }));
    if (!locked) {
      chip.appendChild(h("button", { type: "button", "aria-label": `Remove ${docName(id)}`,
        onclick: () => { selected.delete(id); renderDocs(); } }, icon("x", "icon-sm")));
    }
    chips.appendChild(chip);
  }

  sendBtn.disabled = streaming ? false : !input.value.trim();
}

/* ---------------------------------------------------------
   Conversations sidebar
--------------------------------------------------------- */
function convoTitle(c) {
  if (c.title) return c.title;
  const names = c.pdf_names || [];
  return (names[0] || "Matter") + (names.length > 1 ? ` +${names.length - 1}` : "");
}

function groupLabel(dateStr) {
  if (!dateStr) return "Earlier";
  const iso = /[zZ]|[+-]\d\d:?\d\d$/.test(dateStr) ? dateStr : `${dateStr}Z`;
  const d = new Date(iso);
  if (isNaN(d)) return "Earlier";
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const day = new Date(d); day.setHours(0, 0, 0, 0);
  const diff = Math.round((today - day) / 86400000);
  if (diff <= 0) return "Today";
  if (diff === 1) return "Yesterday";
  if (diff <= 7) return "Previous 7 days";
  return "Earlier";
}

async function loadConversations() {
  try {
    const res = await api("/conversations");
    if (!res.ok) throw new Error("load failed");
    conversations = await res.json();
  } catch (e) {
    if (e.message !== "Session expired") toast("Couldn't load your matters.", "error");
  }
  renderConversations();
}

function renderConversations() {
  const list = $("conversationList");
  list.replaceChildren();
  if (!conversations.length) {
    list.appendChild(h("div", { class: "empty-note", text: "No matters yet. Upload a document and ask your first question." }));
    return;
  }
  const sorted = [...conversations].sort((a, b) => b.id - a.id);
  let lastGroup = "";
  for (const c of sorted) {
    const g = groupLabel(c.created_at);
    if (g !== lastGroup) { list.appendChild(h("div", { class: "group-label", text: g })); lastGroup = g; }

    const title = convoTitle(c);
    const open = h("button", { class: "title", type: "button", text: title, title,
      style: "background:none;border:none;text-align:left;cursor:pointer;padding:0;color:inherit",
      onclick: () => openConversation(c.id) });
    if (c.id === activeId) open.setAttribute("aria-current", "true");
    const rename = h("button", { class: "icon-btn row-btn", type: "button", "aria-label": `Rename "${title}"`, title: "Rename" }, icon("edit"));
    const del = h("button", { class: "icon-btn row-btn", type: "button", "aria-label": `Delete "${title}"`, title: "Delete" }, icon("trash"));
    const item = h("div", { class: `conversation-item${c.id === activeId ? " active" : ""}` }, open, rename, del);
    rename.addEventListener("click", e => { e.stopPropagation(); startRename(c, open, rename, del); });
    del.addEventListener("click", e => { e.stopPropagation(); confirmDelete(c, del); });
    list.appendChild(item);
  }
}

function startRename(c, openBtn, renameBtn, delBtn) {
  const field = h("input", { class: "rename-input", type: "text", value: convoTitle(c), "aria-label": "Matter name", maxlength: "80" });
  openBtn.replaceWith(field);
  renameBtn.hidden = true;
  delBtn.hidden = true;
  field.focus();
  field.select();
  let done = false;
  const finish = async save => {
    if (done) return;
    done = true;
    const v = field.value.trim();
    if (save && v !== (c.title || "")) {
      try {
        const res = await api(`/conversations/${c.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: v }),
        });
        if (!res.ok) throw new Error("rename failed");
        Object.assign(c, await res.json());
      } catch (e) {
        if (e.message !== "Session expired") toast("Couldn't rename this matter.", "error");
      }
    }
    renderConversations();
  };
  field.addEventListener("keydown", e => {
    if (e.key === "Enter") finish(true);
    if (e.key === "Escape") finish(false);
  });
  field.addEventListener("blur", () => finish(true));
}

// Two-step delete: the first click arms the button, the second (within 3s) deletes.
function confirmDelete(c, btn) {
  if (btn.dataset.armed) { deleteConversation(c); return; }
  btn.dataset.armed = "1";
  btn.classList.add("armed");
  btn.replaceChildren(h("span", { text: "Delete?" }));
  btn.style.width = "auto";
  btn.style.padding = "0 8px";
  setTimeout(() => { if (btn.isConnected && btn.dataset.armed) renderConversations(); }, 3000);
}

async function deleteConversation(c) {
  if (streaming && c.id === activeId) controller?.abort();
  try {
    const res = await api(`/conversations/${c.id}`, { method: "DELETE" });
    if (!res.ok && res.status !== 404) throw new Error("delete failed");
  } catch (e) {
    if (e.message !== "Session expired") toast("Couldn't delete this matter.", "error");
    renderConversations();
    return;
  }
  conversations = conversations.filter(x => x.id !== c.id);
  if (c.id === activeId) startNewChat(); else renderConversations();
  toast("Matter deleted");
}

async function openConversation(id) {
  if (streaming) { toast("Wait for the answer to finish, or stop it first."); return; }
  const seq = ++openSeq;
  let convo = conversations.find(c => c.id === id);
  if (!convo) { await loadConversations(); convo = conversations.find(c => c.id === id); }
  if (!convo) return;

  activeId = id;
  activeDocIds = convo.document_ids || [];
  activeDocNames = Object.fromEntries((convo.document_ids || []).map((d, i) => [d, convo.pdf_names?.[i] || "Document"]));
  selected = new Set(activeDocIds.filter(d => docs.some(x => x.id === d && x.status === "ready")));
  lastQuestion = "";

  clearChat();
  chatInner.appendChild(h("div", { class: "empty-note", text: "Loading conversation…", style: "text-align:center" }));
  renderConversations();
  renderDocs();
  if (isMobile()) toggleSidebar(false);

  try {
    const res = await api(`/conversations/${id}/messages`);
    if (seq !== openSeq) return;
    if (!res.ok) throw new Error("load failed");
    const messages = await res.json();
    clearChat();
    messages.forEach(m => addMessage(m.role === "user" ? "user" : "assistant", m.content, { sources: m.sources }));
    scrollToBottom();
  } catch (e) {
    if (seq !== openSeq || e.message === "Session expired") return;
    clearChat();
    toast("Couldn't load this conversation.", "error");
  }
}

function startNewChat() {
  if (streaming) controller?.abort();
  openSeq++;
  activeId = null;
  activeDocIds = [];
  activeDocNames = {};
  selected = new Set();
  lastQuestion = "";
  showEmptyState();
  renderConversations();
  renderDocs();
  if (isMobile()) toggleSidebar(false);
  input.focus();
}

/* ---------------------------------------------------------
   Sidebar (mobile), user menu, theme
--------------------------------------------------------- */
function toggleSidebar(open) {
  if (!isMobile()) {
    const wrap = document.querySelector(".chat-wrapper");
    wrap.classList.toggle("collapsed", !open);
    localStorage.setItem("sidebarCollapsed", open ? "0" : "1");
    $("menuToggle").setAttribute("aria-expanded", String(open));
    return;
  }
  $("sidebar").classList.toggle("open", open);
  $("sidebarBackdrop").classList.toggle("show", open);
  $("menuToggle").setAttribute("aria-expanded", String(open));
}

function setupChrome() {
  const wrap = document.querySelector(".chat-wrapper");
  const savedW = parseInt(localStorage.getItem("sidebarW"), 10);
  if (savedW) document.documentElement.style.setProperty("--sidebar-w", savedW + "px");
  if (localStorage.getItem("sidebarCollapsed") === "1") wrap.classList.add("collapsed");
  $("menuToggle").setAttribute("aria-expanded", String(isMobile() || !wrap.classList.contains("collapsed")));
  $("menuToggle").addEventListener("click", () => {
    toggleSidebar(isMobile() ? !$("sidebar").classList.contains("open") : wrap.classList.contains("collapsed"));
  });

  const rz = $("sidebarResizer");
  rz.addEventListener("pointerdown", e => {
    e.preventDefault();
    rz.setPointerCapture(e.pointerId);
    wrap.classList.add("resizing");
    const left = wrap.getBoundingClientRect().left;
    const move = ev => {
      const w = Math.min(560, Math.max(220, ev.clientX - left));
      document.documentElement.style.setProperty("--sidebar-w", w + "px");
    };
    const up = () => {
      wrap.classList.remove("resizing");
      rz.removeEventListener("pointermove", move);
      rz.removeEventListener("pointerup", up);
      localStorage.setItem("sidebarW", parseInt(getComputedStyle($("sidebar")).width, 10));
    };
    rz.addEventListener("pointermove", move);
    rz.addEventListener("pointerup", up);
  });
  rz.addEventListener("dblclick", () => {
    document.documentElement.style.removeProperty("--sidebar-w");
    localStorage.removeItem("sidebarW");
  });
  $("sidebarBackdrop").addEventListener("click", () => toggleSidebar(false));

  $("userName").textContent = USERNAME;
  $("userMeta").textContent = USERNAME ? `Signed in as ${USERNAME}` : "Signed in";
  $("avatar").textContent = (USERNAME[0] || "?").toUpperCase();

  const dd = $("userDropdown");
  const btn = $("userBtn");
  const closeMenu = () => { dd.hidden = true; btn.setAttribute("aria-expanded", "false"); };
  btn.addEventListener("click", e => {
    e.stopPropagation();
    dd.hidden = !dd.hidden;
    btn.setAttribute("aria-expanded", String(!dd.hidden));
  });
  document.addEventListener("click", e => { if (!dd.contains(e.target)) closeMenu(); });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") { closeMenu(); toggleSidebar(false); }
  });

  $("logoutBtn").addEventListener("click", logout);
  $("themeBtn").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme")
      || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
    const next = cur === "light" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("theme", next);
  });
}

function setupUpload() {
  const dz = $("dropzone");
  const fileInput = $("pdfUpload");
  dz.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => uploadFiles(fileInput.files));

  // drag & drop anywhere on the page
  let depth = 0;
  const hasFiles = e => Array.from(e.dataTransfer?.types || []).includes("Files");
  window.addEventListener("dragenter", e => { if (!hasFiles(e)) return; e.preventDefault(); depth++; $("dropOverlay").classList.add("show"); });
  window.addEventListener("dragover", e => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("dragleave", e => {
    if (!hasFiles(e)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) $("dropOverlay").classList.remove("show");
  });
  window.addEventListener("drop", e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    $("dropOverlay").classList.remove("show");
    uploadFiles(e.dataTransfer.files);
  });
}

function setupComposer() {
  input.addEventListener("input", () => { autosize(); updateComposer(); });
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send(input.value);
    }
  });
  sendBtn.addEventListener("click", () => {
    if (streaming) controller?.abort();
    else send(input.value);
  });
  $("newChatBtn").addEventListener("click", startNewChat);
}

/* ---------------------------------------------------------
   Boot
--------------------------------------------------------- */
setupChrome();
setupUpload();
setupComposer();
setStreaming(false);
showEmptyState();
loadDocuments();
loadConversations();

/* Show the admin link only to admins (the API enforces it regardless). */
fetch("/admin/api/me", { headers: { Authorization: `Bearer ${TOKEN}` } })
  .then(r => { if (r.ok) { const a = document.getElementById("adminLink"); a.hidden = false; a.style.display = "block"; } })
  .catch(() => {});
