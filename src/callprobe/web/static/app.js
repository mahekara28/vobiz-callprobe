// callprobe dashboard: no framework, no build step. State lives here; the server is the
// source of truth (results.json for finished runs, websocket events for the live one).

const $ = (sel) => document.querySelector(sel);
const CHECK_LABEL = {
  language: "Language", latency: "Latency", gaps: "Gaps",
  barge_in: "Barge-in", readback: "Read-back", task: "Task",
};
const PHASE_ORDER = ["queued", "synthesizing", "dialing", "on call", "transcribing", "scoring"];

const state = {
  meta: null,
  mode: "demo",
  langs: new Set(),
  scenarios: new Set(),
  run: null, // {id, target, demo, cases: Map(key -> case|null), order: [keys]}
  phases: new Map(), // key -> phase, for calls in progress
  selectedRun: null,
  audio: null,
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const key = (scenario, language) => `${scenario}/${language}`;
const langInfo = (code) => state.meta.languages.find((l) => l.code === code) || { code, name: code, native: "" };
const scenInfo = (id) => state.meta.scenarios.find((s) => s.id === id) || { id, title: id };

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* not json */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json();
}

// ---------- launcher ----------

function renderLauncher() {
  const demo = state.mode === "demo";
  $("#mode-demo").classList.toggle("on", demo);
  $("#mode-live").classList.toggle("on", !demo);
  $("#mode-live").disabled = !state.meta.live_available;
  $("#mode-live").title = state.meta.live_available ? "" : "Set GRADIUM_API_KEY and restart to call a real agent";
  $("#target-box").hidden = demo;
  const allowed = demo ? new Set(state.meta.demo_languages) : null;
  for (const code of [...state.langs]) if (allowed && !allowed.has(code)) state.langs.delete(code);
  $("#langs").innerHTML = state.meta.languages.map((l) => {
    const off = allowed && !allowed.has(l.code);
    return `<button class="chip ${state.langs.has(l.code) ? "on" : ""}" data-code="${l.code}" ${off ? "disabled" : ""}
      title="${esc(l.name)}">${esc(l.native)}<small>${l.code}</small></button>`;
  }).join("");
  $("#scenarios").innerHTML = state.meta.scenarios.map((s) => `
    <label><input type="checkbox" data-id="${s.id}" ${state.scenarios.has(s.id) ? "checked" : ""}>
      <span><b>${esc(s.title)}</b>${s.barge_in ? '<span class="tag">barge-in</span>' : ""}${s.readback.length ? '<span class="tag">read-back</span>' : ""}
      <p>${esc(s.description)}</p></span></label>`).join("");
  const calls = [...state.scenarios].reduce((n, id) => n + scenInfo(id).languages.filter((c) => state.langs.has(c)).length, 0);
  $("#run-label").textContent = calls ? `Place ${calls} test call${calls === 1 ? "" : "s"}` : "Pick languages and scenarios";
  $("#run-btn").disabled = !calls || state.meta.busy;
  $("#mode-note").textContent = demo
    ? "Demo mode runs offline against a built-in agent with simulated speech. It has one deliberate flaw per language so the report card has something to catch."
    : "Live mode synthesizes callers with Gradium TTS, connects to your agent's Vobiz media stream, and transcribes it with Gradium STT.";
}

function bindLauncher() {
  $("#mode-demo").onclick = () => { state.mode = "demo"; renderLauncher(); };
  $("#mode-live").onclick = () => { state.mode = "live"; renderLauncher(); };
  $("#langs").onclick = (e) => {
    const chip = e.target.closest(".chip");
    if (!chip || chip.disabled) return;
    const code = chip.dataset.code;
    state.langs.has(code) ? state.langs.delete(code) : state.langs.add(code);
    renderLauncher();
  };
  $("#lang-all").onclick = () => {
    const codes = state.mode === "demo" ? state.meta.demo_languages : state.meta.languages.map((l) => l.code);
    const all = codes.every((c) => state.langs.has(c));
    codes.forEach((c) => (all ? state.langs.delete(c) : state.langs.add(c)));
    renderLauncher();
  };
  $("#scenarios").onchange = (e) => {
    const id = e.target.dataset.id;
    e.target.checked ? state.scenarios.add(id) : state.scenarios.delete(id);
    renderLauncher();
  };
  $("#run-btn").onclick = startRun;
  $("#hero-demo").onclick = () => {
    state.mode = "demo";
    state.langs = new Set(state.meta.demo_languages);
    state.scenarios = new Set(state.meta.scenarios.map((s) => s.id));
    renderLauncher();
    startRun();
  };
}

async function startRun() {
  $("#run-error").hidden = true;
  const body = {
    mode: state.mode,
    languages: [...state.langs],
    scenarios: [...state.scenarios],
    target: state.mode === "live" ? $("#target").value.trim() : null,
  };
  try {
    state.meta.busy = true;
    renderLauncher();
    await api("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  } catch (err) {
    state.meta.busy = false;
    renderLauncher();
    $("#run-error").textContent = err.message;
    $("#run-error").hidden = false;
  }
}

// ---------- live events ----------

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/events`);
  ws.onmessage = (msg) => onEvent(JSON.parse(msg.data));
  ws.onclose = () => setTimeout(connect, 1500);
}

function onEvent(ev) {
  if (ev.type === "run_started") {
    state.meta.busy = true;
    state.run = { id: ev.run_id, target: ev.target, demo: ev.demo, cases: new Map(), order: [], live: true };
    for (const c of ev.cases) {
      const k = key(c.scenario, c.language);
      state.run.order.push(k);
      state.run.cases.set(k, null);
      state.phases.set(k, "queued");
    }
    state.selectedRun = ev.run_id;
    renderLauncher();
    renderRun();
  } else if (!state.run || ev.run_id !== state.run.id) {
    return;
  } else if (ev.type === "case_started" || ev.type === "case_phase") {
    state.phases.set(key(ev.scenario, ev.language), ev.phase || "synthesizing");
    renderLive();
    renderMatrix();
  } else if (ev.type === "case_finished") {
    const k = key(ev.case.scenario, ev.case.language);
    state.phases.delete(k);
    state.run.cases.set(k, ev.case);
    renderRun();
  } else if (ev.type === "run_finished" || ev.type === "run_failed") {
    state.meta.busy = false;
    state.run.live = false;
    if (ev.type === "run_failed") {
      $("#run-error").textContent = ev.error;
      $("#run-error").hidden = false;
    }
    renderLauncher();
    loadRuns().then(() => openRun(state.run.id));
  }
}

// ---------- run view ----------

function cases() { return state.run ? state.run.order.map((k) => state.run.cases.get(k)).filter(Boolean) : []; }

function renderRun() {
  $("#hero").hidden = true;
  $("#run-view").hidden = false;
  $("#run-id").textContent = state.run.id;
  $("#run-target").textContent = state.run.target;
  $("#run-demo").hidden = !state.run.demo;
  const done = cases();
  const counts = { pass: 0, fail: 0, error: 0, skip: 0 };
  done.forEach((c) => counts[c.status]++);
  $("#counters").innerHTML = ["pass", "fail", "error"].map((s) =>
    `<div class="counter"><b class="c-${s}">${counts[s]}</b><span>${s}</span></div>`).join("") +
    `<div class="counter"><b>${done.length}/${state.run.order.length}</b><span>calls</span></div>`;
  $("#progress").style.width = `${(100 * done.length) / Math.max(1, state.run.order.length)}%`;
  renderLive();
  renderMatrix();
  renderBoard();
  document.querySelectorAll(".run-item").forEach((el) => el.classList.toggle("on", el.dataset.id === state.run.id));
}

function renderLive() {
  const active = [...state.phases.entries()].filter(([, p]) => p !== "queued");
  $("#live").innerHTML = active.map(([k, phase]) => {
    const [scenario, language] = k.split("/");
    return `<div class="live-call"><span class="pulse"></span><span>${esc(scenInfo(scenario).title)} · ${esc(langInfo(language).native)}</span><span class="phase">${esc(phase)}</span></div>`;
  }).join("");
}

function renderMatrix() {
  if (!state.run) return;
  const scenarios = [...new Set(state.run.order.map((k) => k.split("/")[0]))];
  const langs = [...new Set(state.run.order.map((k) => k.split("/")[1]))];
  const head = `<tr><th class="row"></th>${langs.map((c) => {
    const l = langInfo(c);
    return `<th>${esc(l.name)}${l.native !== l.name ? `<span class="native">${esc(l.native)}</span>` : ""}</th>`;
  }).join("")}</tr>`;
  const rows = scenarios.map((s) => {
    const info = scenInfo(s);
    const cells = langs.map((lang) => {
      const k = key(s, lang);
      if (!state.run.cases.has(k)) return `<td><div class="cell none">not in scenario</div></td>`;
      const c = state.run.cases.get(k);
      if (!c) {
        const phase = state.phases.get(k) || "queued";
        const running = phase !== "queued";
        return `<td><div class="cell pending ${running ? "running" : ""}"><div class="verdict">${esc(phase)}</div><div class="checks">${state.meta.checks.map(() => '<i class="s-skip" style="opacity:.35"></i>').join("")}</div></div></td>`;
      }
      const latency = c.checks.find((x) => x.check === "latency");
      const bars = state.meta.checks.map((name) => {
        const r = c.checks.find((x) => x.check === name);
        return `<i class="s-${r ? r.status : "skip"}" title="${esc(CHECK_LABEL[name])}: ${esc(r ? r.detail : "not run")}"></i>`;
      }).join("");
      return `<td><button class="cell ${c.status}" data-key="${k}">
        <div class="verdict"><span class="dot s-${c.status}"></span>${esc(c.status)}</div>
        <div class="checks">${bars}</div>
        <div class="lat">${latency && latency.value != null ? `${Math.round(latency.value)} ms worst reply` : esc(c.error ? "call failed" : "")}</div>
      </button></td>`;
    }).join("");
    return `<tr><th class="row"><b>${esc(info.title)}</b><small>${esc(s)}</small></th>${cells}</tr>`;
  }).join("");
  $("#matrix").innerHTML = head + rows;
}

function renderBoard() {
  const byLang = new Map();
  for (const c of cases()) {
    const entry = byLang.get(c.language) || { passed: 0, applicable: 0, issues: new Set() };
    for (const r of c.checks) {
      if (r.status === "skip") continue;
      entry.applicable++;
      if (r.status === "pass") entry.passed++;
      else entry.issues.add(CHECK_LABEL[r.check] || r.check);
    }
    if (c.error) entry.issues.add("call error");
    byLang.set(c.language, entry);
  }
  $("#board").innerHTML = [...byLang.entries()].map(([code, e]) => {
    const pct = e.applicable ? Math.round((100 * e.passed) / e.applicable) : 0;
    const color = pct === 100 ? "var(--pass)" : pct >= 70 ? "var(--error)" : "var(--fail)";
    return `<div class="lang-card"><div class="top"><b>${esc(langInfo(code).name)}</b><span class="native">${langInfo(code).native !== langInfo(code).name ? esc(langInfo(code).native) : ""}</span></div>
      <div class="score" style="color:${color}">${pct}%</div>
      <div class="bar"><div style="width:${pct}%;background:${color}"></div></div>
      <div class="issues">${e.issues.size ? `Needs work: ${esc([...e.issues].join(", "))}` : '<span class="c-pass">All checks passed</span>'}</div></div>`;
  }).join("");
}

// ---------- runs list ----------

async function loadRuns() {
  const runs = await api("/api/runs");
  $("#runs").innerHTML = runs.length ? runs.map((r) => {
    const dots = ["pass", "fail", "error"].flatMap((s) => Array(Math.min(r.summary[s], 12)).fill(`<span class="dot s-${s}"></span>`)).join("");
    const when = r.started_at ? new Date(r.started_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
    return `<button class="run-item ${state.selectedRun === r.id ? "on" : ""}" data-id="${r.id}">
      <span class="id">${esc(r.id)}</span><span class="dots">${dots}</span>
      <span class="meta">${r.demo ? "demo · " : ""}${r.calls} calls · ${esc(r.languages.join(", "))} · ${esc(when)}</span></button>`;
  }).join("") : '<p class="note">No runs yet. Try the demo.</p>';
}

async function openRun(id) {
  const data = await api(`/api/runs/${encodeURIComponent(id)}`);
  state.selectedRun = id;
  state.phases.clear();
  state.run = {
    id: data.id, target: data.target, demo: data.demo, live: false,
    order: data.cases.map((c) => key(c.scenario, c.language)),
    cases: new Map(data.cases.map((c) => [key(c.scenario, c.language), c])),
  };
  renderRun();
}

// ---------- call inspector ----------

function timelineSvg(c) {
  const turns = c.turns.filter((t) => t.start_s != null && t.end_s != null);
  const marks = c.marks || [];
  const end = Math.max(1, c.duration_s, ...turns.map((t) => t.end_s));
  const W = 700, L = 64, R = 12, H = 104, x = (t) => L + ((W - L - R) * t) / end;
  const ticks = [];
  const step = end > 30 ? 5 : end > 12 ? 2 : 1;
  for (let t = 0; t <= end; t += step) {
    ticks.push(`<line class="tick" x1="${x(t)}" x2="${x(t)}" y1="8" y2="80"/><text class="tick-label" x="${x(t)}" y="96" text-anchor="middle">${t}s</text>`);
  }
  const bars = turns.map((t) => {
    const y = t.speaker === "caller" ? 18 : 50;
    const w = Math.max(2, x(t.end_s) - x(t.start_s));
    const cut = t.interrupts ? `<line class="cut" x1="${x(t.start_s)}" x2="${x(t.start_s)}" y1="8" y2="80"/>` : "";
    return `${cut}<rect class="${t.speaker}" x="${x(t.start_s)}" y="${y}" width="${w}" height="20" rx="5"><title>${esc(t.speaker)}: ${esc(t.text)}</title></rect>`;
  }).join("");
  const clears = marks.filter((m) => m.kind === "clearAudio").map((m) =>
    `<path class="clear" d="M${x(m.t)} 44 l5 -7 h-10z"><title>clearAudio at ${m.t.toFixed(2)} s</title></path>`).join("");
  return `<svg class="timeline" viewBox="0 0 ${W} ${H}" role="img" aria-label="Call timeline">
    ${ticks.join("")}<text class="lane-label" x="0" y="32">caller</text><text class="lane-label" x="0" y="64">agent</text>${bars}${clears}</svg>`;
}

function inspector(c) {
  const lang = langInfo(c.language);
  const checks = state.meta.checks.map((name) => {
    const r = c.checks.find((x) => x.check === name);
    if (!r) return "";
    const limitKey = { latency: "latency_ms", gaps: "gap_ms", barge_in: "barge_in_ms" }[name];
    const value = r.value != null ? `<div class="value">${Math.round(r.value)}<small> ${esc(r.unit)}${limitKey ? ` / ${state.meta.thresholds[limitKey]} limit` : ""}</small></div>` : "";
    return `<div class="check-card ${r.status}"><div class="name">${esc(CHECK_LABEL[name])}<span class="status-pill ${r.status}">${r.status}</span></div>${value}<p>${esc(r.detail)}</p></div>`;
  }).join("");
  const bubbles = c.turns.map((t) => {
    const clip = t.speaker === "caller" ? `caller-${t.index + 1}` : t.index < 0 ? "agent-greeting" : `agent-${t.index + 1}`;
    const src = c.audio[clip];
    const play = src ? `<button class="play" data-src="/api/runs/${encodeURIComponent(state.run.id)}/audio/${src}" aria-label="Play">▶</button>` : "";
    const who = t.speaker === "caller" ? `caller · ${esc(lang.name)}${t.interrupts ? " · cuts in" : ""}` : t.index < 0 ? "agent · greeting" : "agent";
    return `<div class="bubble ${t.speaker} ${t.interrupts ? "cutin" : ""}"><div class="who">${play}${who}</div><div dir="auto">${esc(t.text || "(nothing transcribed)")}</div></div>`;
  }).join("");
  return `<header><h2>${esc(scenInfo(c.scenario).title)} · ${esc(lang.name)} <span class="muted">${esc(lang.native)}</span></h2>
      <span class="status-pill ${c.status}">${c.status}</span>
      <button class="btn ghost close" id="close">Close</button></header>
    <div class="body">
      ${c.error ? `<div class="call-error">Call problem: ${esc(c.error)}</div>` : ""}
      <div class="section-title" style="margin-top:0"><h3>Timeline</h3><span>${c.duration_s.toFixed(1)} s on the line · voice ${esc(c.voice)}</span></div>
      ${timelineSvg(c)}
      <div class="legend"><span><i style="background:#7aa7ff"></i>caller speaking</span><span><i style="background:var(--vz-primary)"></i>agent audio playing</span><span><i style="background:var(--error)"></i>barge-in / clearAudio</span></div>
      <div class="section-title"><h3>Checks</h3></div>
      <div class="check-grid">${checks}</div>
      <div class="section-title"><h3>Transcript</h3><span>agent side transcribed by ${state.run.demo ? "simulated" : "Gradium"} STT</span></div>
      <div class="transcript">${bubbles}</div>
    </div>`;
}

function openInspector(k) {
  const c = state.run.cases.get(k);
  if (!c) return;
  $("#drawer").innerHTML = inspector(c);
  $("#drawer").hidden = $("#scrim").hidden = false;
  $("#close").onclick = closeInspector;
}

function closeInspector() {
  if (state.audio) state.audio.pause();
  $("#drawer").hidden = $("#scrim").hidden = true;
}

function bindInspector() {
  $("#matrix").onclick = (e) => {
    const cell = e.target.closest("button.cell");
    if (cell) openInspector(cell.dataset.key);
  };
  $("#scrim").onclick = closeInspector;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeInspector(); });
  $("#drawer").addEventListener("click", (e) => {
    const btn = e.target.closest(".play");
    if (!btn) return;
    const same = state.audio && state.audioSrc === btn.dataset.src;
    if (state.audio) { state.audio.pause(); document.querySelectorAll(".play.on").forEach((b) => { b.classList.remove("on"); b.textContent = "▶"; }); }
    if (same) { state.audio = null; state.audioSrc = null; return; }  // second click stops
    state.audio = new Audio(btn.dataset.src);
    state.audioSrc = btn.dataset.src;
    btn.classList.add("on"); btn.textContent = "■";
    state.audio.onended = () => { btn.classList.remove("on"); btn.textContent = "▶"; };
    state.audio.play();
  });
  $("#runs").onclick = (e) => {
    const item = e.target.closest(".run-item");
    if (item) openRun(item.dataset.id);
  };
}

function drawWave() {
  const bars = Array.from({ length: 48 }, (_, i) => {
    const h = 30 + Math.abs(Math.sin(i * 0.55) * 120) + (i % 5) * 8;
    return `<rect x="${i * 12.5}" y="${110 - h / 2}" width="6" height="${h}" rx="3" style="animation-delay:${(i * 0.07).toFixed(2)}s"/>`;
  }).join("");
  $("#wave").innerHTML = bars;
}

async function main() {
  state.meta = await api("/api/meta");
  state.langs = new Set(state.meta.demo_languages);
  state.scenarios = new Set(state.meta.scenarios.map((s) => s.id));
  $("#judge-pill").hidden = !state.meta.judge_available;
  drawWave();
  bindLauncher();
  bindInspector();
  renderLauncher();
  connect();
  await loadRuns();
  const params = new URLSearchParams(location.search);
  if (params.get("run")) {
    await openRun(params.get("run"));
    if (params.get("call")) openInspector(params.get("call"));  // deep link to one call
  }
}

main().catch((err) => { document.body.insertAdjacentHTML("beforeend", `<p class="error-msg" style="padding:24px">callprobe UI failed to start: ${esc(err.message)}</p>`); });
