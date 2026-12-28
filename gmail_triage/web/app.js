"use strict";

const ACTIONS = { reply: "Reply", review: "Review", keep: "Keep", delete: "Delete" };
const LEVELS = { high: "High importance", medium: "Medium importance", low: "Low importance" };
const $ = (id) => document.getElementById(id);
let state = null;
let filter = "all";
let shown = "";

// Email text only ever goes in through textContent, never as HTML.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function post(path) {
  const response = await fetch(path, { method: "POST", headers: { "X-Triage": "1" } });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
}

function time(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function dayAndTime(seconds) {
  const date = new Date(seconds * 1000);
  const away = Math.round((new Date(date).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  const day = { "-1": "yesterday ", 0: "today ", 1: "tomorrow " }[away]
    ?? `${date.toLocaleDateString([], { month: "short", day: "numeric" })} `;
  return day + time(seconds);
}

function received(ms) {
  const date = new Date(ms);
  return date.toDateString() === new Date().toDateString()
    ? time(ms / 1000)
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function gmailLink(item) {
  const account = encodeURIComponent(state.account || "");
  return `https://mail.google.com/mail/?authuser=${account}#all/${encodeURIComponent(item.thread_id)}`;
}

function row(item) {
  const li = el("li");
  li.append(el("div", `action ${item.action}`, ACTIONS[item.action]));

  const text = el("div");
  text.append(el("div", "subject", item.subject));
  text.append(el("div", "meta", `${item.sender} · ${item.category} · ${received(item.received_ms)}`));
  const note = el("p", "note");
  if (item.suspicious) note.append(el("span", "warn", "Suspicious. "));
  if (item.due) {
    const due = new Date(`${item.due}T00:00`).toLocaleDateString([], { month: "short", day: "numeric" });
    note.append(el("strong", "", `Due ${due}. `));
  }
  note.append(item.note);
  text.append(note);
  li.append(text);

  const buttons = el("div", "buttons");
  if (!state.demo) {
    const link = el("a", "", "Open in Gmail");
    link.href = gmailLink(item);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    buttons.append(link);
  }
  const done = el("button", "", "Done");
  done.type = "button";
  done.setAttribute("aria-label", `Mark done: ${item.subject}`);
  done.addEventListener("click", async () => {
    done.disabled = true;
    try {
      await post(`/api/items/${encodeURIComponent(item.id)}/done`);
    } finally {
      done.disabled = false;
      refresh();
    }
  });
  buttons.append(done);
  li.append(buttons);
  return li;
}

function renderStatus() {
  const parts = [];
  if (state.demo) parts.push("Sample data, not your inbox");
  else {
    if (state.account) parts.push(state.account);
    if (state.scanning) parts.push("Checking now…");
    else {
      parts.push(state.last_scan ? `Last checked ${dayAndTime(state.last_scan)}` : "Not checked yet");
      if (state.next_scan) parts.push(`next check ${dayAndTime(state.next_scan)}`);
    }
    if (state.waiting) parts.push(`${state.waiting} more waiting for the next check`);
  }
  $("status").textContent = parts.join(" · ");
  $("scan").hidden = state.demo;
  $("scan").disabled = state.scanning;
  $("error").hidden = !state.error;
  $("error").textContent = state.error || "";
}

function renderFilters() {
  const buttons = ["all", ...Object.keys(ACTIONS)].map((key) => {
    const count = key === "all" ? state.items.length : state.items.filter((i) => i.action === key).length;
    const button = el("button", "", `${ACTIONS[key] || "All"} ${count}`);
    button.type = "button";
    button.setAttribute("aria-pressed", String(filter === key));
    button.addEventListener("click", () => {
      filter = key;
      render();
      $("filters").querySelector('[aria-pressed="true"]').focus();
    });
    return button;
  });
  $("filters").replaceChildren(...buttons);
}

function renderList() {
  const items = state.items.filter((i) => filter === "all" || i.action === filter);
  const sections = [];
  for (const [level, title] of Object.entries(LEVELS)) {
    const group = items.filter((i) => i.importance === level);
    if (!group.length) continue;
    const heading = el("h2", "", `${title} `);
    heading.append(el("span", "", String(group.length)));
    const list = el("ul");
    list.append(...group.map(row));
    sections.push(heading, list);
  }
  if (!sections.length) sections.push(el("p", "empty", "Nothing here right now."));
  $("list").replaceChildren(...sections);
}

function render() {
  renderStatus();
  // Rebuild only on a change, so keyboard focus survives the background refresh.
  const key = JSON.stringify([filter, state.account, state.items]);
  if (key === shown) return;
  shown = key;
  renderFilters();
  renderList();
}

async function refresh() {
  try {
    const response = await fetch("/api/state");
    if (!response.ok) throw new Error(String(response.status));
    state = await response.json();
    render();
  } catch {
    $("error").hidden = false;
    $("error").textContent = "The agent is not running. Start it again, and this page will reconnect.";
  }
}

$("scan").addEventListener("click", async () => {
  $("scan").disabled = true;
  $("status").textContent = "Checking now…";
  try {
    await post("/api/scan");
  } finally {
    setTimeout(refresh, 1000);
  }
});

refresh();
setInterval(refresh, 5000);
