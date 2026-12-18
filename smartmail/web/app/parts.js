// Mail-specific building blocks shared by several screens.
import * as api from "./api.js";
import { h, icon, menu, dialog, field, toast, oops } from "./ui.js";
import { state, senderByName, emit, setCounts } from "./store.js";

export const VIEWS = [
  ["inbox", "Inbox", "#/"], ["needs", "Needs you", "#/v/needs"], ["starred", "Starred", "#/v/starred"], ["snoozed", "Snoozed", "#/v/snoozed"],
  ["archive", "Archive", "#/v/archive"], ["sent", "Sent", "#/v/sent"], ["trash", "Trash", "#/v/trash"],
];
export const viewName = (v) => (VIEWS.find((x) => x[0] === v) || [v, v])[1];
export const PRIORITIES = [["urgent", "Urgent"], ["high", "High"], ["normal", "Normal"], ["low", "Low"]];
export const KIND = { agent: "agent", watcher: "watcher", app: "app", system: "system", user: "you" };

// Priority: a small solid dot plus the word, only for urgent and high.
export function priorityEl(p, always = false) {
  if (!always && p !== "urgent" && p !== "high") return null;
  return h("span", { class: "prio", "data-p": p }, h("span", { class: "dot" }), (PRIORITIES.find((x) => x[0] === p) || [p, p])[1]);
}
export const kindTag = (kind) => kind && kind !== "user" ? h("span", { class: "kind-tag" }, KIND[kind] || kind) : null;

export function tile(from, size = "") {
  const s = senderByName(from?.name), t = h("span", { class: "tile " + size, "aria-hidden": "true" });
  fillTile(t, from, s);
  return t;
}
export function fillTile(t, from, s = senderByName(from?.name)) {
  if (from?.kind === "user") { t.textContent = (state.me?.name || state.me?.email || "Y").trim()[0].toUpperCase(); t.classList.add("me-tile"); return; }
  if (s?.emoji) { t.textContent = s.emoji; t.classList.add("emoji"); return; }
  const n = (from?.name || "?").replace(/[^\p{L}\p{N}]/gu, "");
  t.textContent = (n[0] || "?").toUpperCase();
}

export const isSnoozed = (m) => m.snoozed_until && Date.parse(m.snoozed_until) > Date.now();
// Does a mail belong in a list? (ctx = {view, label, sender, q, mailbox}). Search and mailbox lists can't be judged here: null.
export function fits(m, ctx) {
  if (ctx.q) return null;
  if (ctx.mailbox) return m.trashed_at ? false : null;   // one row per thread: the list reloads instead
  const inbox = !m.archived && !m.trashed_at && !isSnoozed(m) && m.from?.kind !== "user";
  let ok = {
    inbox, needs: inbox && ((m.needs_reply && !m.replied) || (!m.read_at && m.priority === "urgent")),
    starred: m.starred && !m.trashed_at, snoozed: isSnoozed(m) && !m.trashed_at, archive: m.archived && !m.trashed_at,
    trash: !!m.trashed_at, sent: m.from?.kind === "user" && !m.trashed_at, all: !m.trashed_at,
  }[ctx.view || "inbox"];
  if (ctx.label) ok = ok && (m.labels || []).includes(ctx.label);
  if (ctx.sender) { const s = state.senders.find((x) => String(x.id) === String(ctx.sender)); ok = ok && !!s && m.from?.name === s.name; }
  return !!ok;
}

// ---- actions on one mail; every one answers the updated mail and tells listeners ----
export async function patchMail(id, body) {
  const r = await api.patch(`/mails/${id}`, body);
  emit("mail-updated", r.mail);
  return r.mail;
}
export async function bulk(ids, action) {
  if (!ids.length) return;
  const r = await api.post("/mails/bulk", { ids, action });
  emit("bulk", { ids, action });
  refreshCounts();
  return r;
}
export async function trashMail(id) { await api.del(`/mails/${id}`); emit("removed", [id]); refreshCounts(); }
export async function restoreMail(id) { const r = await api.post(`/mails/${id}/restore`); emit("mail-updated", r.mail); refreshCounts(); return r.mail; }
export async function deleteForever(id) { await api.del(`/mails/${id}?forever=1`); emit("removed", [id]); }
export async function refreshCounts() { try { setCounts((await api.get("/mails?view=inbox&limit=1")).counts); } catch { /* the stream will catch up */ } }

// Snooze choices; run(iso|null)
function at(d, hh, mm = 0) { const x = new Date(d); x.setHours(hh, mm, 0, 0); return x; }
export function snoozeMenu(anchor, mail, run) {
  const now = new Date(), tom = new Date(now); tom.setDate(now.getDate() + 1);
  const nextWeek = new Date(now); nextWeek.setDate(now.getDate() + ((8 - now.getDay()) % 7 || 7));
  const fmt = (d) => d.toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const evening = at(now, 18);
  const items = [
    { head: "Snooze until" },
    { label: "In 1 hour", hint: fmt(new Date(now.getTime() + 3600e3)), run: () => run(new Date(now.getTime() + 3600e3)) },
    evening > now ? { label: "This evening", hint: fmt(evening), run: () => run(evening) } : null,
    { label: "Tomorrow morning", hint: fmt(at(tom, 8)), run: () => run(at(tom, 8)) },
    { label: "Next week", hint: fmt(at(nextWeek, 8)), run: () => run(at(nextWeek, 8)) },
    { label: "Pick a time…", run: () => pickTime(run) },
    isSnoozed(mail) ? { sep: true } : null,
    isSnoozed(mail) ? { label: "Unsnooze", run: () => run(null) } : null,
  ];
  menu(anchor, items);
}
function pickTime(run) {
  const d = new Date(Date.now() + 3 * 3600e3); d.setMinutes(0, 0, 0);
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const inp = h("input", { type: "datetime-local", value: local, required: true });
  dialog("Snooze until", field("Date and time", inp, "The mail comes back to the inbox then."), [{ label: "Cancel" },
    { label: "Snooze", primary: true, run: () => { const t = new Date(inp.value); if (isNaN(t) || t <= new Date()) { toast("Pick a time in the future.", "bad"); return false; } run(t); } }]);
}
export async function snooze(mail, d) {
  try {
    const m = await patchMail(mail.id, { snoozed_until: d ? new Date(d).toISOString().replace(/\.\d{3}Z$/, "Z") : null });
    toast(d ? `Snoozed until ${new Date(d).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : "Back in the inbox", "good");
    refreshCounts();
    return m;
  } catch (e) { oops(e); }
}

export function priorityMenu(anchor, mail, done) {
  menu(anchor, [{ head: "Priority" }, ...PRIORITIES.map(([p, t]) => ({ label: t, checked: mail.priority === p, run: async () => {
    try { done(await patchMail(mail.id, { priority: p })); } catch (e) { oops(e); }
  } }))]);
}

export const fromName = (m) => m.from?.kind === "user" ? "You" : (m.from?.name || "Unknown");
export const summaryOf = (m) => m.ai?.summary || m.preview || "";
export const clipIcon = () => icon("clip", 14);
