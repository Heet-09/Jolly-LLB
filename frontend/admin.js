const TOKEN = localStorage.getItem("token");
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => (n ?? 0).toLocaleString();
const ms = n => n == null ? "–" : n >= 1000 ? (n / 1000).toFixed(2) + " s" : Math.round(n) + " ms";
const pct = x => (x * 100).toFixed(1) + "%";
const bytes = b => b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(1) + " KB" : b < 1073741824 ? (b / 1048576).toFixed(1) + " MB" : (b / 1073741824).toFixed(2) + " GB";
const ago = iso => { if (!iso) return "–"; const d = (Date.now() - Date.parse(iso + (/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? "" : "Z"))) / 1000; return d < 60 ? "just now" : d < 3600 ? Math.floor(d / 60) + "m ago" : d < 86400 ? Math.floor(d / 3600) + "h ago" : Math.floor(d / 86400) + "d ago"; };
const dur = s => s < 3600 ? Math.floor(s / 60) + "m" : s < 86400 ? (s / 3600).toFixed(1) + "h" : (s / 86400).toFixed(1) + "d";

async function api(path, opts = {}) {
  const r = await fetch("/admin/api" + path, { ...opts, headers: { Authorization: "Bearer " + TOKEN } });
  if (r.status === 401) { ["token", "user_id", "username"].forEach(k => localStorage.removeItem(k)); location.href = "/login"; throw new Error("expired"); }
  if (r.status === 403) throw new Error("You are not an admin. Set ADMIN_USERNAMES in the backend environment or flag users.is_admin.");
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

const card = (k, v, s = "", cls = "") => `<div class="card ${cls}"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`;
const table = (cols, rows, empty = "Nothing to show") => rows.length
  ? `<div class="wrap"><table><thead><tr>${cols.map(c => `<th class="${c.n ? "n" : ""}">${c.h}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${cols.map(c => `<td class="${c.n ? "n" : ""}">${c.f(r)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
  : `<p class="muted">${empty}</p>`;

/* Minimal SVG bar/line chart. series: [{name,color,values}], labels: x labels */
function chart(labels, series, { stacked = false, line = false } = {}) {
  if (!labels.length) return `<p class="muted">No data in this window</p>`;
  const W = 600, H = 150, P = 4, n = labels.length;
  const totals = labels.map((_, i) => stacked ? series.reduce((a, s) => a + s.values[i], 0) : Math.max(...series.map(s => s.values[i])));
  const max = Math.max(1, ...totals), bw = (W - 2 * P) / n;
  let body = "";
  if (line) {
    body = series.map(s => `<polyline fill="none" stroke="${s.color}" stroke-width="2" points="${s.values.map((v, i) => `${P + bw * (i + .5)},${H - P - (v / max) * (H - 2 * P)}`).join(" ")}"/>`).join("");
  } else {
    labels.forEach((_, i) => {
      let y = H - P;
      series.forEach((s, j) => {
        const h = (s.values[i] / max) * (H - 2 * P);
        const w = stacked ? bw * .7 : bw * .7 / series.length;
        const x = P + bw * i + bw * .15 + (stacked ? 0 : j * w);
        if (h > 0) body += `<rect x="${x}" y="${stacked ? y - h : H - P - h}" width="${w}" height="${h}" fill="${s.color}" rx="1"><title>${esc(labels[i])} · ${esc(s.name)}: ${s.values[i]}</title></rect>`;
        if (stacked) y -= h;
      });
    });
  }
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${body}</svg>
    <div class="legend">${series.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}<span style="margin-left:auto">max ${fmt(Math.round(max))} · ${esc(labels[0])} → ${esc(labels[n - 1])}</span></div>`;
}
const C = { a: "#c9a24b", b: "#4f8fe0", c: "#5cc9a0", d: "#f08080" };

const views = {
  async overview() {
    const [o, ai, sys] = await Promise.all([api("/overview"), api(`/ai?hours=${range()}`), api("/system")]);
    const down = Object.entries(sys.checks).filter(([, c]) => !c.ok);
    const d = o.documents_by_status;
    return `<div class="grid">
      ${card("System", down.length ? "Degraded" : "Healthy", down.length ? down.map(([k]) => k).join(", ") + " down" : "all checks passing", down.length ? "bad" : "good")}
      ${card("Users", fmt(o.users), `+${o.new_users_24h} in 24h`)}
      ${card("Active users (24h)", fmt(o.active_users_24h))}
      ${card("Questions (24h)", fmt(o.questions_24h), `${o.errors_24h} errors`, o.errors_24h ? "warn" : "")}
      ${card("Conversations", fmt(o.conversations), `${fmt(o.messages)} messages`)}
      ${card("Documents", fmt(o.documents), `${d.ready || 0} ready · ${d.failed || 0} failed · ${(d.pending || 0) + (d.processing || 0)} in progress`, d.failed ? "warn" : "")}
      ${card("Stored", bytes(o.storage_bytes))}
      ${card("Uptime", dur(sys.http.uptime_s), `${fmt(sys.http.total_requests)} requests`)}
    </div>
    <div class="two">
      <div class="card"><h2>Questions &amp; errors</h2>${chart(ai.series.map(s => s.t), [{ name: "questions", color: C.a, values: ai.series.map(s => s.questions) }, { name: "errors", color: C.d, values: ai.series.map(s => s.errors) }])}</div>
      <div class="card"><h2>Answer latency (p50 / p95)</h2>${chart(ai.series.map(s => s.t), [{ name: "p50", color: C.c, values: ai.series.map(s => s.p50_ms) }, { name: "p95", color: C.b, values: ai.series.map(s => s.p95_ms) }], { line: true })}</div>
    </div>`;
  },

  async ai() {
    const a = await api(`/ai?hours=${range()}`);
    const lbl = a.series.map(s => s.t);
    const c = a.config;
    return `<div class="grid">
      ${card("Questions", fmt(a.questions), `model ${esc(a.model)}`)}
      ${card("Error rate", pct(a.error_rate), `${a.by_status.error} failed`, a.error_rate > .05 ? "bad" : "good")}
      ${card("Latency p50 / p95", `${ms(a.latency_ms.p50)}`, `p95 ${ms(a.latency_ms.p95)} · p99 ${ms(a.latency_ms.p99)}`)}
      ${card("Time to first token", ms(a.ttft_ms.p50), `p95 ${ms(a.ttft_ms.p95)}`)}
      ${card("Retrieval time", ms(a.retrieval_ms.p50), `p95 ${ms(a.retrieval_ms.p95)}`)}
      ${card("No-context rate", pct(a.no_context_rate), "retrieval found nothing — answers may refuse or hallucinate", a.no_context_rate > .1 ? "warn" : "")}
      ${card("Tokens in / out", `${fmt(a.tokens.prompt)}`, `${fmt(a.tokens.completion)} out · ~${fmt(a.tokens.avg_per_question)}/question${a.tokens.estimated_share ? ` · ${pct(a.tokens.estimated_share)} estimated` : ""}`)}
      ${card("Avg chunks → LLM", a.retrieval.avg_chunks, `${fmt(a.retrieval.avg_context_chars)} / ${fmt(a.retrieval.context_limit_chars)} chars of context`, a.retrieval.avg_context_chars >= a.retrieval.context_limit_chars * .95 ? "warn" : "")}
      ${card("Avg answer length", fmt(a.avg_answer_chars) + " ch", `${a.retrieval.avg_sources} sources cited avg`)}
    </div>
    <div class="two">
      <div class="card"><h2>Token usage</h2>${chart(lbl, [{ name: "prompt", color: C.b, values: a.series.map(s => s.prompt_tokens) }, { name: "completion", color: C.a, values: a.series.map(s => s.completion_tokens) }], { stacked: true })}</div>
      <div class="card"><h2>Volume &amp; failures</h2>${chart(lbl, [{ name: "questions", color: C.a, values: a.series.map(s => s.questions) }, { name: "errors", color: C.d, values: a.series.map(s => s.errors) }])}</div>
    </div>
    <div class="two">
      <div class="card"><h2>Top users</h2>${table([{ h: "User", f: r => esc(r.username) }, { h: "Questions", n: 1, f: r => fmt(r.questions) }, { h: "Tokens", n: 1, f: r => fmt(r.tokens) }], a.top_users)}</div>
      <div class="card"><h2>Pipeline configuration</h2>${table([{ h: "Setting", f: r => esc(r[0]) }, { h: "Value", f: r => esc(r[1]) }], Object.entries(c))}</div>
    </div>`;
  },

  async events() {
    const status = evFilter;
    const rows = await api(`/events?limit=100${status ? "&status=" + status : ""}`);
    return `<div class="card"><h2>Question log
      <select id="evStatus" style="float:right;font-size:13px"><option value="">all</option><option value="ok">ok</option><option value="empty">empty</option><option value="error">error</option></select></h2>
      ${table([
      { h: "When", f: r => ago(r.at) }, { h: "User", f: r => esc(r.user || "–") },
      { h: "Status", f: r => `<span class="pill ${r.status}">${r.status}</span>` },
      { h: "Question", f: r => `<div class="trunc" title="${esc(r.question)}">${esc(r.question)}</div>${r.error ? `<div style="color:var(--danger);font-size:12px">${esc(r.error)}</div>` : ""}` },
      { h: "Chunks", n: 1, f: r => r.n_chunks }, { h: "Retrieval", n: 1, f: r => ms(r.retrieval_ms) },
      { h: "TTFT", n: 1, f: r => ms(r.ttft_ms) }, { h: "Total", n: 1, f: r => ms(r.total_ms) },
      { h: "Tokens", n: 1, f: r => fmt(r.tokens) }], rows, "No questions logged yet")}</div>`;
  },

  async ingestion() {
    const d = await api("/ingestion");
    const cols = [{ h: "File", f: r => `<div class="trunc">${esc(r.filename)}</div>` }, { h: "User", f: r => esc(r.user || "–") },
      { h: "Status", f: r => `<span class="pill ${r.status}">${r.status}</span>` }, { h: "Size", n: 1, f: r => bytes(r.size) },
      { h: "Uploaded", f: r => ago(r.created_at) }, { h: "Error", f: r => r.error ? `<span style="color:var(--danger)">${esc(r.error).slice(0, 160)}</span>` : "" }];
    return `<div class="grid">${card("Stuck > 15 min", d.stuck, "pending/processing too long", d.stuck ? "bad" : "good")}${card("Failed (latest 20)", d.failed.length, "", d.failed.length ? "warn" : "good")}</div>
      <div class="card" style="margin-bottom:16px"><h2>Failed documents</h2>${table(cols, d.failed, "No failures 🎉")}</div>
      <div class="card"><h2>Recent uploads</h2>${table(cols, d.recent)}</div>`;
  },

  async users() {
    const rows = await api("/users");
    return `<div class="card"><h2>Users (${rows.length})</h2>${table([
      { h: "User", f: r => esc(r.username) + (r.is_admin ? ' <span class="pill">admin</span>' : "") },
      { h: "Joined", f: r => ago(r.created_at) }, { h: "Last asked", f: r => ago(r.last_active) },
      { h: "Chats", n: 1, f: r => r.conversations }, { h: "Docs", n: 1, f: r => r.documents },
      { h: "Storage", n: 1, f: r => bytes(r.storage_bytes) }, { h: "Questions", n: 1, f: r => fmt(r.questions) },
      { h: "Tokens", n: 1, f: r => fmt(r.tokens) }], rows)}</div>`;
  },

  async system() {
    const s = await api("/system"), h = s.http;
    const checks = Object.entries(s.checks);
    const errTotal = Object.entries(h.status_classes);
    return `<div class="grid">
      ${checks.map(([k, c]) => card(k.replace("_", " "), `<span class="dot" style="background:var(--${c.ok ? "success" : "danger"})"></span>${c.ok ? "OK" : "DOWN"}`, esc(c.detail) + ` · ${c.ms} ms`, c.ok ? "" : "bad")).join("")}
      ${card("Environment", esc(s.env), `storage: ${esc(s.storage_backend)}`)}
      ${card("Process", s.process.rss_mb ? s.process.rss_mb + " MB" : "Python " + esc(s.process.python), s.process.rss_mb ? `CPU ${s.process.cpu_percent}% · ${s.process.threads} threads` : "install psutil for memory/CPU")}
      ${card("HTTP status", errTotal.map(([k, v]) => `${k}: ${fmt(v)}`).join(" · ") || "–", "since last restart (this worker)")}
    </div>
    <div class="card" style="margin-bottom:16px"><h2>Requests per minute (last 30 min)</h2>${chart(h.per_minute.map(m => new Date(m.minute * 60000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })), [{ name: "requests", color: C.a, values: h.per_minute.map(m => m.requests) }, { name: "5xx", color: C.d, values: h.per_minute.map(m => m.errors) }])}</div>
    <div class="two">
      <div class="card"><h2>Routes</h2>${table([{ h: "Route", f: r => esc(r.route) }, { h: "Count", n: 1, f: r => fmt(r.count) }, { h: "5xx", n: 1, f: r => r.errors }, { h: "Avg", n: 1, f: r => ms(r.avg_ms) }, { h: "p95", n: 1, f: r => ms(r.p95_ms) }], h.routes)}</div>
      <div class="card"><h2>Recent server errors</h2>${table([{ h: "When", f: r => ago(new Date(r.ts * 1000).toISOString()) }, { h: "Route", f: r => esc(r.route) }, { h: "Status", f: r => r.status }, { h: "Error", f: r => esc(r.error || "") }], h.recent_errors, "No 5xx errors 🎉")}</div>
    </div>`;
  },
};

const range = () => $("range").value;
let tab = "overview", busy = false, evFilter = "";

async function render() {
  if (busy) return;
  busy = true;
  try {
    const html = await views[tab]();
    $("view").innerHTML = html;
    $("updated").textContent = "Updated " + new Date().toLocaleTimeString();
    const ev = $("evStatus");
    if (ev) { ev.value = evFilter; ev.onchange = () => { evFilter = ev.value; render(); }; }
  } catch (e) {
    $("view").innerHTML = `<p class="err">${esc(e.message)}</p>`;
  } finally { busy = false; }
}

$("tabs").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  tab = b.dataset.t;
  document.querySelectorAll("#tabs button").forEach(x => x.classList.toggle("on", x === b));
  render();
});
$("refresh").onclick = render;
$("range").onchange = render;
setInterval(() => { if (!document.hidden && tab !== "events") render(); }, 15000);
render();
