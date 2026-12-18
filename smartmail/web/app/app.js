// Entry point: auth gate, top bar, hash router, live updates and global keyboard shortcuts.
import * as api from "./api.js";
import { $, h, icon, menu, toast } from "./ui.js";
import { state, on, loadLabels, loadSenders, loadMailboxes, loadHealth, startLive, stopLive, resetChrome } from "./store.js";
import { gate } from "./pages/auth.js";
import { mailPage } from "./pages/mail.js";
import { watchersPage } from "./pages/watchers.js";
import { sendersPage } from "./pages/senders.js";
import { settingsPage } from "./pages/settings.js";
import { openPalette } from "./pages/palette.js";
import { openCompose } from "./pages/compose.js";

// The mailbox open in the list (or the one of the open thread), so Write picks it as the default "To".
function currentBox() {
  const m = parseHash().path.match(/^\/agent\/(.+)$/) || (state.lastList || "").match(/^#\/agent\/(.+)$/);
  return m ? decodeURIComponent(m[1]) : "";
}

function parseHash() {
  const raw = location.hash.slice(1) || "/";
  const [path, query = ""] = raw.split("?");
  return { path, params: new URLSearchParams(query) };
}

export function go(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}

const SECTIONS = [
  ["inbox", "Inbox", "#/"],
  ["needs", "Needs you", "#/v/needs"],
  ["watchers", "Watchers", "#/watchers"],
  ["senders", "Senders", "#/senders"],
];

// ---- top bar ----
function buildTop() {
  const top = $("#top");
  const q = h("input", {
    id: "q", type: "search", placeholder: "Search mail", "aria-label": "Search mail", autocomplete: "off",
    onkeydown: (e) => {
      if (e.key === "Escape") { q.blur(); }
      else if (e.key === "Enter") {
        e.preventDefault();
        const v = q.value.trim();
        go(v ? "#/search/" + encodeURIComponent(v) : "#/");
      }
    },
    oninput: () => {
      if (!q.value && location.hash.startsWith("#/search/")) go("#/");
    },
  });
  const needsBadge = h("span", { class: "badge", hidden: true });
  const links = SECTIONS.map(([id, label, href]) => h("a", { href, "data-sec": id }, label, id === "needs" ? needsBadge : null));

  const meBtn = h("button", {
    class: "me", type: "button", "aria-label": "Account menu", "aria-haspopup": "menu",
    onclick: (e) => menu(e.currentTarget, [
      { head: state.me.name || state.me.email },
      state.me.name ? { head: state.me.email } : null,
      { label: "Settings", run: () => go("#/settings") },
      { label: "AI access", run: () => go("#/settings?section=ai") },
      { label: "Mailboxes", run: () => go("#/settings?section=mailboxes") },
      { label: "Activity", run: () => go("#/settings?section=activity") },
      { label: "Trash", run: () => go("#/v/trash") },
      { sep: true },
      { label: "Command palette", hint: navigator.platform?.startsWith("Mac") ? "⌘K" : "Ctrl K", run: () => openPalette(go) },
      { label: "Sign out", run: async () => { try { await api.post("/auth/logout"); } catch { /* already gone */ } signedOut(); } },
    ]),
  }, (state.me.name || state.me.email || "?").trim()[0].toUpperCase());

  const burger = h("button", {
    class: "icon-btn burger", type: "button", "aria-label": "Menu", "aria-expanded": "false",
    onclick: () => { const o = top.classList.toggle("open"); burger.setAttribute("aria-expanded", String(o)); },
  }, icon("list", 20));

  top.replaceChildren(h("div", { class: "bar" },
    h("a", { class: "brand", href: "#/", "aria-label": "Ping Mail" },
      h("img", { src: "icon.svg", alt: "", width: 24, height: 24 }),
      h("span", {}, "Ping Mail")),
    h("nav", { "aria-label": "Primary" }, links),
    h("label", { class: "search" }, icon("search", 15), q, h("kbd", {}, "/")),
    h("button", { type: "button", class: "btn primary small write", title: "Write to an agent (c)", onclick: () => openCompose(currentBox(), go) }, icon("edit", 14), h("span", {}, "Write")),
    meBtn,
    burger));
  updateBadges();
  markNav();
}

function updateBadges() {
  const b = $("#top .badge");
  if (!b) return;
  const n = state.counts.needs || 0;
  b.hidden = !n;
  b.textContent = n ? String(n) : "";
}

function markNav() {
  const { path } = parseHash();
  let cur = "inbox";
  if (path === "/v/needs") cur = "needs";
  else if (path === "/watchers") cur = "watchers";
  else if (path === "/senders") cur = "senders";
  else if (path === "/settings") cur = "";
  else if (path.startsWith("/m/")) cur = state.lastList === "#/v/needs" ? "needs" : "inbox";

  document.querySelectorAll("#top nav a").forEach((a) => {
    if (a.dataset.sec === cur) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const q = $("#q");
  if (q && document.activeElement !== q) {
    const m = path.match(/^\/search\/(.+)$/);
    q.value = m ? decodeURIComponent(m[1]) : "";
  }
  const top = $("#top");
  if (top) {
    top.classList.remove("open");
    top.querySelector(".burger")?.setAttribute("aria-expanded", "false");
  }
}

on((type) => { if (type === "counts") updateBadges(); });

let active = null, booted = false, seq = 0;

function clearActive() {
  if (active) {
    if (typeof active === "function") active();
    else active.dispose?.();
    active = null;
  }
}

function signedOut() {
  state.me = null;
  state.labels = [];
  state.senders = [];
  state.mailboxes = [];
  booted = false;
  stopLive();
  clearActive();
  resetChrome();
  $("#top").replaceChildren();
  render();
}
addEventListener("signed-out", () => { if (state.me) { toast("You were signed out.", "bad"); signedOut(); } });

function mailRoute(path) {
  let m;
  if (path === "/" || path === "") return { ctx: { view: "inbox" } };
  if ((m = path.match(/^\/v\/(\w+)$/))) return { ctx: { view: m[1] } };
  if ((m = path.match(/^\/label\/(.+)$/))) return { ctx: { view: "all", label: decodeURIComponent(m[1]) } };
  if ((m = path.match(/^\/sender\/(\d+)$/))) return { ctx: { view: "all", sender: m[1] } };
  if ((m = path.match(/^\/search\/(.+)$/))) return { ctx: { view: "all", q: decodeURIComponent(m[1]) } };
  if ((m = path.match(/^\/agent\/(.+)$/))) return { ctx: { view: "mailbox", mailbox: decodeURIComponent(m[1]) } };
  if ((m = path.match(/^\/m\/(\d+)$/))) return { open: m[1] };
  return null;
}

export async function render() {
  const mine = ++seq, main = $("#main"), { path, params } = parseHash();

  if (!state.me) {
    clearActive();
    try {
      state.me = (await api.get("/auth/me")).user;
    } catch (e) {
      if (mine !== seq) return;
      if (e.status && e.status !== 401) {
        main.replaceChildren(h("div", { class: "lonely" },
          h("h1", {}, "Can't open Ping Mail"),
          h("p", { class: "dim" }, e.message),
          h("button", { class: "btn", onclick: () => render() }, "Try again")));
        return;
      }
      const s = await api.get("/auth/state").catch(() => ({ needs_owner: false, registration_open: false }));
      if (mine !== seq) return;
      main.replaceChildren(gate(s, (user) => {
        state.me = user;
        location.hash = "#/";
        render();
      }));
      return;
    }
  }
  if (mine !== seq) return;

  if (!$("#top .bar")) buildTop();
  if (!booted) {
    booted = true;
    startLive();
    Promise.allSettled([loadLabels(), loadSenders(), loadMailboxes(), loadHealth()]);
  }
  markNav();

  const mr = mailRoute(path);
  if (mr) {
    if (!mr.open) state.lastList = location.hash || "#/";
    document.body.classList.add("is-mail");
    if (active?.kind !== "mail") {
      clearActive();
      active = mailPage(main);
    }
    active.update(mr);
    return;
  }

  document.body.classList.remove("is-mail");
  clearActive();

  try {
    if (path === "/watchers") active = await watchersPage(main, params);
    else if (path === "/senders") active = await sendersPage(main, params);
    else if (path === "/settings") active = await settingsPage(main, params);
    else { go("#/"); return; }
  } catch (e) {
    if (mine === seq) {
      main.replaceChildren(h("div", { class: "lonely" },
        h("h1", {}, "Something went wrong"),
        h("p", { class: "dim" }, e.message)));
    }
    return;
  }
  if (mine !== seq) { clearActive(); return; }
  scrollTo(0, 0);
}

addEventListener("hashchange", render);

// ---- keyboard shortcuts ----
const typing = (t) => t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));
let gAt = 0;

addEventListener("keydown", (e) => {
  if (!state.me) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (!$("dialog.pal")) openPalette(go);
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || $("dialog[open]") || $(".menu")) return;

  const k = e.key;
  if (k === "/") { e.preventDefault(); $("#q")?.focus(); return; }
  if (k === "c") { e.preventDefault(); openCompose(currentBox(), go); return; }
  if (gAt && Date.now() - gAt < 1200) {
    gAt = 0;
    if (k === "i") { e.preventDefault(); go("#/"); return; }
    if (k === "n") { e.preventDefault(); go("#/v/needs"); return; }
    if (k === "w") { e.preventDefault(); go("#/watchers"); return; }
    if (k === "s") { e.preventDefault(); go("#/senders"); return; }
  }
  if (k === "g") { gAt = Date.now(); return; }

  active?.keys?.(e);
});

render();
