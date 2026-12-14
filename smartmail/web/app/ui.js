// Small DOM helpers. Text is always set as text, never as HTML. Styles go through the CSSOM (CSP has no inline styles).
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "style") for (const [p, x] of Object.entries(v)) p.startsWith("--") ? el.style.setProperty(p, x) : (el.style[p] = x);
    else if (k === "list" || k === "form" || k.startsWith("aria-") || k.startsWith("data-")) el.setAttribute(k, v === true ? "true" : v);
    else if (k in el && typeof v !== "string") el[k] = v;
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}
// A copy of a <template> from index.html (its first element).
export function el(id) { return document.importNode(document.getElementById(id).content, true).firstElementChild; }
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const PATHS = {
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16.5 16.5 21 21", copy: "M9 9h10v11H9zM5 15V4h10", more: "M5 12h.01M12 12h.01M19 12h.01",
  archive: "M4 5h16v4H4zM5 9v10h14V9M10 13h4", star: "M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.8 6.8 19.6l1-5.8-4.3-4.1 5.9-.8z",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2", bin: "M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13", unread: "M4 6h16v12H4zM4 7l8 6 8-6",
  read: "M4 10l8-6 8 6v9H4zM4 10l8 5 8-5", link: "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
  reply: "M10 8 5 12l5 4M5 12h9a5 5 0 0 1 5 5v1", clip: "M17 9l-6.5 6.5a2.5 2.5 0 0 1-3.5-3.5L14 5a4 4 0 0 1 5.7 5.7L12.5 18", down: "M6 9l6 6 6-6",
  check: "M5 12.5 10 17l9-10", x: "M6 6l12 12M18 6 6 18", back: "M15 5l-7 7 7 7", list: "M4 6h16M4 12h16M4 18h16", refresh: "M20 11a8 8 0 0 0-14-4L4 9M4 4v5h5M4 13a8 8 0 0 0 14 4l2-2M20 20v-5h-5",
  plus: "M12 5v14M5 12h14", edit: "M4 20h4L19 9l-4-4L4 16zM13 7l4 4", play: "M7 5l12 7-12 7z", restore: "M4 12a8 8 0 1 0 3-6.2M4 4v4h4", ext: "M14 4h6v6M20 4l-9 9M18 14v5H5V6h5",
  file: "M6 3h8l4 4v14H6zM14 3v4h4", dl: "M12 4v11M7 10l5 5 5-5M5 20h14",
};
export function icon(name, size = 16, fill = false) {
  const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: fill ? "currentColor" : "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", class: "i" })) s.setAttribute(k, v);
  p.setAttribute("d", PATHS[name]); s.append(p); return s;
}
export const iconBtn = (name, label, onclick, extra = "") => h("button", { type: "button", class: "icon-btn " + extra, title: label, "aria-label": label, onclick }, icon(name));

// toast(text, kind, {label, run}) — an optional action button
export function toast(text, kind = "", action) {
  const box = $("#toasts");
  const t = h("div", { class: "toast " + kind, role: kind === "bad" ? "alert" : "status" }, h("span", {}, text),
    action ? h("button", { type: "button", class: "toast-act", onclick: () => { t.remove(); action.run(); } }, action.label) : null);
  if (typeof box.showPopover === "function") {
    box.popover = "manual"; if (box.matches(":popover-open")) box.hidePopover();
    box.append(t); box.showPopover();   // again each time, so it sits above any open dialog
  } else { box.append(t); }
  const life = action ? 7000 : 3800;
  setTimeout(() => t.classList.add("out"), life);
  setTimeout(() => { t.remove(); if (typeof box.hidePopover === "function" && !box.children.length && box.matches(":popover-open")) box.hidePopover(); }, life + 400);
}
export const oops = (e) => toast(e?.message || String(e), "bad");

export async function copy(text, done = "Copied") {
  try { await navigator.clipboard.writeText(text); } catch {  // plain-HTTP pages have no Clipboard API
    const t = h("textarea", { style: { position: "fixed", opacity: 0 } }); t.value = text;
    document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
  }
  toast(done, "good");
}

// ---- time ----
const ms = (iso) => Date.parse(iso);
export function rel(iso) {   // list times: "now", "12 min", "14:32", "Mon", "3 Dec", "3 Dec 2025"
  if (!iso) return "";
  const d = new Date(iso), s = (Date.now() - d) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return Math.floor(s / 60) + " min";
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  if (s < 6 * 86400) return d.toLocaleDateString(undefined, { weekday: "short" });
  if (d.getFullYear() === now.getFullYear()) return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
export function ago(iso) {
  if (!iso) return "never";
  const s = Math.round((Date.now() - ms(iso)) / 1000), a = Math.abs(s), fut = s < 0;
  const t = a < 60 ? "a few seconds" : a < 3600 ? Math.round(a / 60) + " min" : a < 86400 ? Math.round(a / 3600) + " h" : Math.round(a / 86400) + " d";
  return a < 10 ? "just now" : fut ? "in " + t : t + " ago";
}
export const when = (iso) => iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export function bytes(n) { if (n == null) return ""; if (n < 1024) return n + " B"; if (n < 1048576) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + " KB"; return (n / 1048576).toFixed(1) + " MB"; }
export const timeEl = (iso, text = rel(iso)) => h("time", { datetime: iso || "", title: when(iso) }, text);

// ---- dialogs and menus ----
export function dialog(title, body, actions = [], cls = "") {
  const d = h("dialog", { class: "dlg " + cls, "aria-label": title });
  const close = () => d.close();
  d.append(h("form", { method: "dialog", class: "dlg-in", onsubmit: (e) => e.preventDefault() },
    h("header", {}, h("h2", {}, title), h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: close }, icon("x"))),
    h("div", { class: "dlg-body" }, body),
    actions.length ? h("footer", {}, actions.map((a) => h("button", {
      type: a.primary ? "submit" : "button", class: "btn " + (a.primary ? "primary" : a.danger ? "danger" : ""),
      onclick: async (e) => {
        e.preventDefault();
        const b = e.currentTarget; b.disabled = true;
        try { if (await a.run?.() !== false) close(); } catch (err) { oops(err); } finally { b.disabled = false; }
      } }, a.label))) : null));
  d.addEventListener("close", () => d.remove());
  d.addEventListener("mousedown", (e) => e.target === d && close());
  document.body.append(d); d.showModal();
  return { el: d, close };
}
export const confirmBox = (title, text, label, run) => dialog(title, h("p", {}, text), [{ label: "Cancel" }, { label, danger: true, run }]);

export function field(label, input, hint) {
  return h("label", { class: "field" }, h("span", {}, label), input, hint ? h("small", {}, hint) : null);
}
export function toggle(checked, onchange, label) {
  const i = h("input", { type: "checkbox", role: "switch", class: "switch", checked: !!checked, "aria-label": label });
  i.addEventListener("change", () => onchange(i.checked, i));
  return i;
}
export function select(options, value, onchange, label) {
  const s = h("select", { "aria-label": label }, options.map(([v, t]) => h("option", { value: v, selected: v === value }, t)));
  if (onchange) s.addEventListener("change", () => onchange(s.value, s));
  return s;
}

// A floating menu next to a button. items: {label, run, danger, off, checked} or {head} or {sep:true}.
export function menu(anchor, items) {
  document.querySelector(".menu")?._close?.();
  const m = h("div", { class: "menu", role: "menu" }, items.filter(Boolean).map((it) => it.head
    ? h("div", { class: "menu-head" }, it.head)
    : it.sep ? h("div", { class: "menu-sep" })
    : h("button", { type: "button", role: "menuitem", class: it.danger ? "bad" : "", disabled: !!it.off, "aria-checked": it.checked ? "true" : null, onclick: () => { close(); it.run(); } },
      h("span", {}, it.label), it.hint ? h("small", {}, it.hint) : null)));
  const close = () => { m.remove(); removeEventListener("pointerdown", away, true); removeEventListener("keydown", keys, true); };
  m._close = close;
  const away = (e) => { if (!m.contains(e.target) && !anchor.contains(e.target)) close(); };
  const keys = (e) => {
    const bs = [...m.querySelectorAll("button:not(:disabled)")], i = bs.indexOf(document.activeElement);
    if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); close(); anchor.focus(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); bs[(i + 1) % bs.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); bs[(i - 1 + bs.length) % bs.length]?.focus(); }
    else if (e.key !== "Enter" && e.key !== " " && e.key !== "Tab") e.stopPropagation();
  };
  document.body.append(m);
  const r = anchor.getBoundingClientRect(), w = m.offsetWidth;
  m.style.top = Math.max(8, Math.min(r.bottom + 4, innerHeight - m.offsetHeight - 8)) + "px";
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
  setTimeout(() => { addEventListener("pointerdown", away, true); addEventListener("keydown", keys, true); });
  m.querySelector("button:not(:disabled)")?.focus();
  return close;
}
