// Shared state, the live stream (SSE, with polling as the fallback), the document title, the favicon and
// browser notifications.
import * as api from "./api.js";
import { $, toast } from "./ui.js";

export const state = {
  me: null, counts: { inbox: 0, unread: 0, needs: 0, starred: 0, snoozed: 0, mailboxes: {} },
  labels: [], senders: [], mailboxes: [], health: null, live: false, lastList: "#/",
};
const subs = new Set();
export const on = (fn) => { subs.add(fn); return () => subs.delete(fn); };
export const emit = (type, data) => subs.forEach((f) => { try { f(type, data); } catch (e) { console.error(e); } });

export function setCounts(c) {
  if (!c) return;
  const before = JSON.stringify(state.counts);
  state.counts = { ...state.counts, ...c };
  if (JSON.stringify(state.counts) !== before) { chrome(); emit("counts", state.counts); }
  // a mailbox was made or deleted somewhere: fetch the list again
  const names = Object.keys(state.counts.mailboxes || {}).sort().join(",");
  if (state.me && names !== state.mailboxes.map((b) => b.name).sort().join(",")) loadMailboxes().catch(() => {});
}
function chrome() {
  const n = state.counts.unread || 0;
  document.title = n ? `(${n}) Ping Mail` : "Ping Mail";
  const fav = $("#fav"), href = state.counts.needs > 0 ? "icon.svg" : "icon-plain.svg";
  if (fav && fav.getAttribute("href") !== href) fav.setAttribute("href", href);
}

let labelsTimer = null;
export async function loadLabels() { state.labels = (await api.get("/labels")).labels || []; emit("labels"); }
export function refreshLabelsSoon() { clearTimeout(labelsTimer); labelsTimer = setTimeout(() => loadLabels().catch(() => {}), 400); }
export async function loadSenders() { state.senders = (await api.get("/senders")).senders || []; emit("senders"); }
export const senderByName = (name) => state.senders.find((s) => s.name === name);
export async function loadMailboxes() { state.mailboxes = (await api.get("/mailboxes")).mailboxes || []; emit("mailboxes"); return state.mailboxes; }
export const mailboxByName = (name) => state.mailboxes.find((b) => b.name === name);
export const boxLabel = (name) => mailboxByName(name)?.display || name;
export const senderById = (id) => state.senders.find((s) => String(s.id) === String(id));
export async function loadHealth() { try { state.health = await (await fetch("/api/v1/health")).json(); } catch { state.health = null; } emit("health"); return state.health; }

// ---- browser notifications (only after the user allowed them in Settings) ----
const NOTE_KEY = "smartmail.notify";
export const notifyWanted = () => localStorage.getItem(NOTE_KEY) === "1" && "Notification" in window && Notification.permission === "granted";
export function setNotifyWanted(on) { localStorage.setItem(NOTE_KEY, on ? "1" : "0"); }
function systemNote(mail) {
  if (!document.hidden || !notifyWanted()) return;
  try {
    const n = new Notification(mail.subject || "New mail", { body: `${mail.from?.name || ""}: ${mail.ai?.summary || mail.preview || ""}`.slice(0, 200), icon: "icon.svg", tag: "sm-" + mail.id });
    n.onclick = () => { window.focus(); location.hash = "#/m/" + mail.id; n.close(); };
  } catch { /* some browsers only allow notifications from a service worker */ }
}

// ---- live ----
let es = null, poll = null, retry = null, wait = 1000, running = false;
function onMail(e) {
  let d; try { d = JSON.parse(e.data); } catch { return; }
  if (!d?.mail) return;
  if (d.notify === "loud" && d.new !== false) {
    toast(`${d.mail.from?.name || "New mail"}: ${d.mail.subject}`, d.mail.priority === "urgent" ? "bad" : "", { label: "Open", run: () => { location.hash = "#/m/" + d.mail.id; } });
    systemNote(d.mail);
  }
  emit("mail", d);
  refreshLabelsSoon();
  if (!senderByName(d.mail.from?.name) && d.mail.from?.kind !== "user") loadSenders().catch(() => {});
}
async function pollOnce() {
  try {
    const r = await api.get("/mails?view=inbox&limit=1");
    setCounts(r.counts);
    if (r.mails?.[0]) emit("poll", r.mails[0]);
  } catch { /* offline; try again later */ }
}
function connect() {
  if (!running) return;
  es = new EventSource("/api/v1/stream");
  es.onopen = () => { wait = 1000; state.live = true; clearInterval(poll); poll = null; emit("live"); };
  es.addEventListener("mail", onMail);
  es.addEventListener("changed", (e) => { try { const d = JSON.parse(e.data); emit("changed", d.ids || []); refreshLabelsSoon(); } catch { /* bad event */ } });
  es.addEventListener("counts", (e) => { try { const d = JSON.parse(e.data); setCounts(d.counts || d); } catch { /* bad event */ } });
  es.onerror = () => {
    es.close(); es = null; state.live = false; emit("live");
    if (!running) return;
    if (!poll) { pollOnce(); poll = setInterval(pollOnce, 30000); }
    retry = setTimeout(connect, wait); wait = Math.min(wait * 2, 60000);
  };
}
export function startLive() { if (running) return; running = true; connect(); }
export function stopLive() { running = false; es?.close(); es = null; clearInterval(poll); poll = null; clearTimeout(retry); state.live = false; }
addEventListener("visibilitychange", () => { if (!document.hidden && running && !es) { clearTimeout(retry); wait = 1000; connect(); } });
export const resetChrome = () => { document.title = "Ping Mail"; const f = $("#fav"); if (f) f.setAttribute("href", "icon-plain.svg"); };
