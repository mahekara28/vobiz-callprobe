// callprobe page: a form that rings your phone, then the call as it happens.
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  agent: "restaurant",
  custom: "custom",
  started: 0,
  timer: 0,
  source: null,
  turns: [],
  languages: [],
  rotation: 0,
};

const CAUSES = {
  NORMAL_CLEARING: "Call ended",
  completed: "Call ended",
  USER_BUSY: "The line was busy",
  NO_ANSWER: "No answer",
  ORIGINATOR_CANCEL: "Call cancelled",
  CALL_REJECTED: "The call was declined",
  failed: "The call could not be placed",
};

function seconds(ms) {
  return ms == null ? "–" : (ms / 1000).toFixed(1) + " s";
}

function showWord(lang) {
  const word = $("word");
  word.classList.add("out");
  setTimeout(() => {
    word.textContent = lang.native;
    word.lang = lang.code;
    word.classList.remove("out");
  }, 250);
}

function rotateHeadline() {
  clearInterval(state.rotation);
  let i = 0;
  state.rotation = setInterval(() => {
    i = (i + 1) % state.languages.length;
    showWord(state.languages[i]);
  }, 2200);
}

function pinHeadline(code) {
  // during a call the headline names the call's language, not a rotating one
  clearInterval(state.rotation);
  const lang = state.languages.find((l) => l.code === code);
  if (lang) showWord(lang);
}

function renderAgents(agents) {
  const box = $("agents");
  const all = [...agents, { id: state.custom, title: "Your own", blurb: "Write what the agent should do." }];
  for (const a of all) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "agent";
    b.setAttribute("role", "radio");
    b.dataset.id = a.id;
    b.innerHTML = "<b></b><small></small>";
    b.querySelector("b").textContent = a.title;
    b.querySelector("small").textContent = a.blurb;
    b.addEventListener("click", () => pickAgent(a.id));
    box.appendChild(b);
  }
  pickAgent(state.agent);
}

function pickAgent(id) {
  state.agent = id;
  for (const b of $("agents").children) b.setAttribute("aria-checked", String(b.dataset.id === id));
  $("instructions").hidden = id !== state.custom;
}

async function load() {
  const setup = await (await fetch("/api/setup")).json();
  state.custom = setup.custom;
  state.languages = setup.languages;
  const select = $("language");
  for (const l of setup.languages) {
    const o = document.createElement("option");
    o.value = l.code;
    o.textContent = l.native === l.name ? l.name : `${l.native} · ${l.name}`;
    select.appendChild(o);
  }
  select.value = localStorage.getItem("callprobe.language") || "hi";
  $("to").value = localStorage.getItem("callprobe.to") || "";
  renderAgents(setup.agents);
  rotateHeadline();
  if (!setup.ready) {
    $("setup").hidden = false;
    $("call").disabled = true;
    for (const m of setup.missing) {
      const li = document.createElement("li");
      li.innerHTML = "<code></code><span></span>";
      li.querySelector("code").textContent = m.name;
      li.querySelector("span").textContent = m.how;
      $("missing").appendChild(li);
    }
  }
}

function showError(text) {
  $("error").textContent = text;
  $("error").hidden = !text;
}

async function call(event) {
  event.preventDefault();
  showError("");
  const body = {
    to: $("to").value,
    language: $("language").value,
    agent: state.agent,
    instructions: $("instructions").value,
  };
  $("call").disabled = true;
  try {
    const r = await fetch("/api/calls", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Could not place the call");
    localStorage.setItem("callprobe.to", body.to);
    localStorage.setItem("callprobe.language", body.language);
    watch(data.id);
  } catch (e) {
    showError(e.message);
    $("call").disabled = false;
  }
}

// ---- the live call --------------------------------------------------------------------------

// The transcript scrolls inside its own frame. New lines keep it pinned to the bottom, unless
// you have scrolled up to read something: then it stays where you are.
function follow(change) {
  const box = $("transcript");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const result = change();
  if (atBottom) box.scrollTop = box.scrollHeight;
  return result;
}

function line(kind, text) {
  return follow(() => {
    const li = document.createElement("li");
    li.className = `line ${kind}`;
    li.dir = "auto";
    li.textContent = text;
    $("transcript").appendChild(li);
    return li;
  });
}

function setState(text, dot) {
  $("state").textContent = text;
  $("dot").className = dot || "";
}

function tick() {
  const s = Math.floor((Date.now() - state.started) / 1000);
  $("clock").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function summarize() {
  const turns = state.turns.filter((t) => !t.greeting && t.total_ms != null);
  if (!turns.length) return;
  const avg = (k) => turns.reduce((n, t) => n + (t[k] || 0), 0) / turns.length;
  const total = avg("total_ms");
  $("avg").textContent = seconds(total);
  const parts = { hear: avg("hear_ms"), think: avg("think_ms"), speak: avg("speak_ms") };
  const sum = parts.hear + parts.think + parts.speak || 1;
  for (const [k, v] of Object.entries(parts)) $("bar").querySelector("." + k).style.width = `${(v / sum) * 100}%`;
  $("summary").hidden = false;
}

function watch(id) {
  history.replaceState(null, "", `?call=${id}`);
  document.body.classList.add("in-call");
  window.scrollTo({ top: 0 });
  $("form").hidden = true;
  $("setup").hidden = true;
  $("live").hidden = false;
  $("transcript").innerHTML = "";
  $("summary").hidden = true;
  $("again").hidden = true;
  $("clock").textContent = "";
  state.turns = [];
  setState("Ringing your phone…", "ringing");

  let hearing = null;
  const agentLines = {};
  const source = new EventSource(`/api/calls/${id}/events`);
  state.source = source;

  source.onmessage = (msg) => {
    const e = JSON.parse(msg.data);
    if (e.type === "dialing") {
      pinHeadline(e.language);
    } else if (e.type === "answered") {
      setState("Live", "live");
      state.started = Date.now();
      state.timer = setInterval(tick, 500);
    } else if (e.type === "hearing") {
      hearing = hearing || line("caller pending", "");
      follow(() => (hearing.textContent = e.text));
    } else if (e.type === "caller") {
      if (hearing) hearing.remove();
      hearing = null;
      line("caller", e.text);
    } else if (e.type === "agent_partial") {
      agentLines[e.turn] = agentLines[e.turn] || line("agent", "");
      follow(() => (agentLines[e.turn].textContent = e.text));
    } else if (e.type === "agent") {
      const li = agentLines[e.turn];
      if (!e.text) {
        if (li) li.remove();
        return;
      }
      const el = li || line("agent", e.text);
      el.textContent = e.text + (e.interrupted ? " —" : "");
      const t = document.createElement("div");
      t.className = "timing";
      t.innerHTML = e.greeting
        ? `<b>${seconds(e.total_ms)}</b><span>from pick-up to first words</span>`
        : `<b>${seconds(e.total_ms)}</b><span>hear ${seconds(e.hear_ms)}</span><span>think ${seconds(e.think_ms)}</span><span>speak ${seconds(e.speak_ms)}</span>`;
      follow(() => el.appendChild(t));
      state.turns.push(e);
      summarize();
    } else if (e.type === "note" || e.type === "error") {
      line(e.type === "error" ? "note bad" : "note", e.text);
    } else if (e.type === "ended") {
      if (hearing) hearing.remove();
      clearInterval(state.timer);
      const label = CAUSES[e.cause] || `Call ended (${e.cause})`;
      setState(e.duration_s ? `${label} · ${e.duration_s} s` : label, "");
      $("again").hidden = false;
      source.close();
      setTimeout(loadRecordings, 1500); // the recording is written just after the call ends
    }
  };
  source.onerror = () => {
    if (source.readyState !== EventSource.CLOSED) return; // the browser is reconnecting
    setState("This call is no longer available", "");
    $("again").hidden = false;
  };
}

// ---- recent calls ---------------------------------------------------------------------------

function when(iso) {
  const d = new Date(iso);
  const day = d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return `${day} · ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
}

function mmss(s) {
  s = Math.round(s || 0);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

async function showTranscript(rec, box, button) {
  if (!box.hidden) {
    box.hidden = true;
    button.textContent = "Transcript";
    return;
  }
  if (!box.childElementCount) {
    const data = await (await fetch(`/api/recordings/${rec.id}`)).json();
    for (const t of data.transcript || []) {
      const li = el("li", `line ${t.who}`, t.text);
      li.dir = "auto";
      if (t.who === "agent" && t.total_ms != null) {
        const timing = el("div", "timing");
        timing.append(el("b", "", seconds(t.total_ms)));
        if (t.greeting) timing.append(el("span", "", "from pick-up to first words"));
        else for (const k of ["hear", "think", "speak"]) timing.append(el("span", "", `${k} ${seconds(t[k + "_ms"])}`));
        li.append(timing);
      }
      box.append(li);
    }
    if (!box.childElementCount) box.append(el("li", "line note", "Nothing was said on this call."));
  }
  box.hidden = false;
  button.textContent = "Hide transcript";
}

function renderRecording(rec) {
  const li = el("li", "rec");
  const top = el("div", "rec-top");
  const title = el("div", "rec-title");
  title.append(el("b", "", rec.agent || "Call"), el("span", "rec-lang", rec.language_name || rec.language));
  top.append(title, el("span", "mono rec-meta", `${when(rec.started)} · ${mmss(rec.duration_s)}`));

  const audio = el("audio");
  audio.controls = true;
  audio.preload = "none";
  audio.src = `/api/recordings/${rec.id}/audio`;

  const actions = el("div", "rec-actions");
  if (rec.avg_ms != null) actions.append(el("span", "mono rec-avg", `avg reply ${seconds(rec.avg_ms)}`));
  const transcript = el("ol", "transcript rec-transcript");
  transcript.hidden = true;
  const show = el("button", "link", "Transcript");
  show.type = "button";
  show.addEventListener("click", () => showTranscript(rec, transcript, show));
  const download = el("a", "link", "Download");
  download.href = audio.src;
  download.download = `callprobe-${rec.id}.wav`;
  const del = el("button", "link danger", "Delete");
  del.type = "button";
  del.addEventListener("click", async () => {
    if (!confirm("Delete this recording from your computer?")) return;
    const r = await fetch(`/api/recordings/${rec.id}`, { method: "DELETE" });
    if (r.ok || r.status === 404) loadRecordings();
  });
  actions.append(show, download, del);
  li.append(top, audio, actions, transcript);
  return li;
}

async function loadRecordings() {
  try {
    const data = await (await fetch("/api/recordings")).json();
    $("recent").hidden = !data.enabled || !data.recordings.length;
    $("recfolder").textContent = data.enabled ? "saved on this computer" : "";
    $("recfolder").title = data.folder || "";
    $("recs").replaceChildren(...data.recordings.map(renderRecording));
  } catch {
    $("recent").hidden = true;
  }
}

function reset() {
  history.replaceState(null, "", "/");
  document.body.classList.remove("in-call");
  rotateHeadline();
  if (state.source) state.source.close();
  clearInterval(state.timer);
  $("live").hidden = true;
  $("form").hidden = false;
  $("call").disabled = false;
  loadRecordings();
}

$("form").addEventListener("submit", call);
$("again").addEventListener("click", reset);
load().then(() => {
  const id = new URLSearchParams(location.search).get("call");
  if (id) watch(id); // a refresh during a call keeps watching it
  loadRecordings();
});
