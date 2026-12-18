// ⌘K / Ctrl+K command palette: jump to views, agents, labels, senders, watchers, settings; search mails live.
import * as api from "../api.js";
import { h, rel } from "../ui.js";
import { state } from "../store.js";
import { VIEWS, fromName, priorityEl } from "../parts.js";

export function openPalette(navigate) {
  const input = h("input", { type: "text", placeholder: "Jump to a view, label, sender, watcher, or search mail…", "aria-label": "Command palette", autocomplete: "off", spellcheck: "false" });
  const list = h("ul", { class: "pal-list", role: "listbox" });
  const d = h("dialog", { class: "pal", "aria-label": "Command palette" }, h("div", { class: "pal-in" },
    input,
    list,
    h("div", { class: "pal-foot dim small" },
      h("span", {}, h("kbd", {}, "↑"), h("kbd", {}, "↓"), " move"),
      h("span", {}, h("kbd", {}, "↵"), " open"),
      h("span", {}, h("kbd", {}, "esc"), " close"))));

  const base = [
    ...VIEWS.map(([v, t, href]) => ({ group: "View", label: t, hint: v === "needs" && state.counts.needs ? `${state.counts.needs}` : v === "inbox" && state.counts.unread ? `${state.counts.unread} unread` : "", href })),
    { group: "Go", label: "Watchers", href: "#/watchers" },
    { group: "Go", label: "Senders", href: "#/senders" },
    { group: "Go", label: "Settings", href: "#/settings" },
    { group: "Go", label: "AI access & API keys", href: "#/settings?section=ai" },
    { group: "Go", label: "Mailboxes", href: "#/settings?section=mailboxes" },
    { group: "Go", label: "Activity log", href: "#/settings?section=activity" },
  ];

  let watchers = [], mails = [], items = [], sel = 0, searchTimer = null, searchSeq = 0;

  // Load watchers in the background so they're searchable too.
  api.get("/watchers").then((r) => { watchers = r.watchers || []; if (d.open) draw(); }).catch(() => {});

  const run = (i) => {
    const it = items[i]; if (!it) return;
    d.close();
    navigate(it.href);
  };

  function collect(q) {
    const out = [];
    const match = (s) => !q || String(s || "").toLowerCase().includes(q);
    for (const a of base) if (match(a.label) || match(a.group)) out.push(a);
    for (const b of state.mailboxes) {
      if (match(b.display) || match(b.name) || match("agent")) out.push({ group: "Agent", label: b.display, hint: `${b.name}@agents`, href: "#/agent/" + encodeURIComponent(b.name) });
    }
    for (const l of state.labels) {
      if (match(l.name) || match("label")) out.push({ group: "Label", label: l.name, hint: l.unread ? `${l.unread} unread` : `${l.count}`, href: "#/label/" + encodeURIComponent(l.name) });
    }
    for (const s of state.senders) {
      if (match(s.name) || match(s.kind) || match("sender")) out.push({ group: "Sender", label: (s.emoji ? s.emoji + " " : "") + s.name, hint: s.kind, href: "#/sender/" + s.id });
    }
    for (const w of watchers) {
      if (match(w.name) || match(w.kind) || match("watcher")) out.push({ group: "Watcher", label: w.name, hint: w.kind, href: "#/watchers" });
    }
    if (q) {
      for (const m of mails) {
        out.push({ group: "Mail", mail: m, label: m.subject || "(no subject)", hint: `${fromName(m)} · ${rel(m.updated_at || m.created_at)}`, href: "#/m/" + m.id });
      }
      out.push({ group: "Search", label: `Search all mail for “${input.value.trim()}”`, href: "#/search/" + encodeURIComponent(input.value.trim()) });
    }
    return out.slice(0, 40);
  }

  function draw() {
    const q = input.value.trim().toLowerCase();
    items = collect(q);
    sel = Math.min(sel, Math.max(0, items.length - 1));
    list.replaceChildren(...(items.length ? items.map((it, i) => h("li", {
      role: "option", "aria-selected": i === sel ? "true" : "false", class: "pal-item",
      onclick: () => run(i),
      onmousemove: () => { if (sel !== i) { sel = i; mark(); } },
    },
      h("span", { class: "pal-tag" }, it.group),
      it.mail ? priorityEl(it.mail.priority) : null,
      h("strong", { class: "pal-lbl" }, it.label),
      it.hint ? h("span", { class: "dim small pal-hint" }, it.hint) : null)) : [h("li", { class: "pal-none dim" }, "Nothing matches.")]));
  }

  const mark = () => {
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", i === sel ? "true" : "false"));
    list.children[sel]?.scrollIntoView({ block: "nearest" });
  };

  input.addEventListener("input", () => {
    sel = 0;
    const raw = input.value.trim();
    clearTimeout(searchTimer);
    if (raw.length < 2) { mails = []; draw(); return; }
    draw();
    const mine = ++searchSeq;
    searchTimer = setTimeout(async () => {
      try {
        const r = await api.get("/mails" + api.qs({ view: "all", q: raw, limit: 8 }));
        if (mine !== searchSeq || !d.open) return;
        mails = r.mails || [];
        draw();
      } catch { /* ignore transient search errors */ }
    }, 180);
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, items.length - 1); mark(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); run(sel); }
  });

  d.addEventListener("close", () => { clearTimeout(searchTimer); d.remove(); });
  d.addEventListener("mousedown", (e) => e.target === d && d.close());
  document.body.append(d);
  d.showModal();
  draw();
  input.focus();
}
