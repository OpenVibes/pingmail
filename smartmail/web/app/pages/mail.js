// The mail screen: index | list | reading pane on wide screens, one pane on narrow ones. It stays mounted while
// the hash moves between mail routes, so the list keeps its place when you open a mail.
import * as api from "../api.js";
import { h, el, icon, iconBtn, rel, when, toast, oops, copy, confirmBox, menu, plural, $ } from "../ui.js";
import { state, on, senderById, setCounts, mailboxByName, boxLabel } from "../store.js";
import { VIEWS, viewName, priorityEl, kindTag, fillTile, fits, patchMail, bulk, trashMail, restoreMail, deleteForever, snooze, fromName, summaryOf, clipIcon, refreshCounts } from "../parts.js";
import { reader } from "./read.js";
import { openCompose } from "./compose.js";

const PAGE = 50;
const wide = () => matchMedia("(min-width: 861px)").matches;
const sameCtx = (a, b) => a && b && a.view === b.view && a.label === b.label && a.sender === b.sender && a.q === b.q && a.mailbox === b.mailbox;
const agentHref = (name) => "#/agent/" + encodeURIComponent(name);

export function mailPage(main) {
  let ctx = null, items = [], done = false, loading = false, listSeq = 0, cursor = -1, rd = null;
  const sel = new Set(), recent = new Map();   // ids we changed ourselves in the last seconds (skip their echo)
  let lastClicked = null;
  const rowsById = new Map();

  // ---- skeleton ----
  const idx = h("nav", { class: "idx", "aria-label": "Mailboxes" });
  const idxBtn = iconBtn("list", "Mailboxes", (e) => openIdxMenu(e.currentTarget), "idx-btn");
  const all = h("input", { type: "checkbox", class: "sel-all", "aria-label": "Select all loaded mails" });
  const title = h("h1", { class: "l-title" });
  const sub = h("span", { class: "l-sub dim" });
  const refresh = iconBtn("refresh", "Refresh", () => loadList(true));
  const writeBtn = h("button", { type: "button", class: "btn small write-here", title: "Write to this agent", hidden: true, onclick: () => openCompose(ctx?.mailbox, (hash) => { location.hash = hash; }) }, icon("edit", 14), "Write");
  const head = h("div", { class: "l-head" }, idxBtn, h("label", { class: "pick" }, all), h("div", { class: "l-tt" }, title, sub), writeBtn, refresh);
  const bulkBar = h("div", { class: "l-bulk", role: "toolbar", "aria-label": "Selected mails", hidden: true });
  const rows = h("div", { class: "rows", role: "listbox", "aria-label": "Mails", tabindex: "0" });
  const sentinel = h("div", { class: "sentinel" });
  const listPane = h("section", { class: "list-pane" }, head, bulkBar, h("div", { class: "rows-scroll" }, rows, sentinel));
  const readPane = h("section", { class: "read-pane" });
  const root = h("div", { class: "mail", "data-open": "0" }, idx, listPane, readPane);
  main.replaceChildren(root);
  const scroller = listPane.querySelector(".rows-scroll");

  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) more(); }, { root: scroller, rootMargin: "400px" });
  io.observe(sentinel);

  // ---- index (mailboxes + labels) ----
  function idxItems() {
    const c = state.counts, active = activeHash();
    const n = { inbox: c.unread, needs: c.needs, starred: c.starred, snoozed: c.snoozed };
    const boxN = c.mailboxes || {};
    return [
      ...VIEWS.map(([v, t, href]) => h("a", { href, class: "ix", "aria-current": active === href ? "page" : null }, h("span", {}, t), n[v] ? h("span", { class: "n" + (v === "needs" ? " needs" : "") }, n[v]) : null)),
      state.mailboxes.length ? h("div", { class: "ix-head" }, "Agents") : null,
      ...state.mailboxes.map((b) => { const href = agentHref(b.name); return h("a", { href, class: "ix lab agent", title: `${b.name}@agents`, "aria-current": active === href ? "page" : null }, h("span", {}, b.display), boxN[b.name] ? h("span", { class: "n needs" }, boxN[b.name]) : null); }),
      state.labels.length ? h("div", { class: "ix-head" }, "Labels") : null,
      ...state.labels.map((l) => { const href = "#/label/" + encodeURIComponent(l.name); return h("a", { href, class: "ix lab", "aria-current": active === href ? "page" : null }, h("span", {}, l.name), l.unread ? h("span", { class: "n" }, l.unread) : null); }),
    ];
  }
  function drawIdx() { idx.replaceChildren(...idxItems()); }
  function openIdxMenu(anchor) {
    const c = state.counts, n = { inbox: c.unread, needs: c.needs, starred: c.starred, snoozed: c.snoozed };
    const boxN = c.mailboxes || {};
    menu(anchor, [...VIEWS.map(([v, t, href]) => ({ label: t, hint: n[v] ? String(n[v]) : "", run: () => { location.hash = href; } })),
      state.mailboxes.length ? { head: "Agents" } : null,
      ...state.mailboxes.map((b) => ({ label: b.display, hint: boxN[b.name] ? String(boxN[b.name]) : "", run: () => { location.hash = agentHref(b.name); } })),
      state.labels.length ? { head: "Labels" } : null,
      ...state.labels.map((l) => ({ label: l.name, hint: l.unread ? String(l.unread) : "", run: () => { location.hash = "#/label/" + encodeURIComponent(l.name); } }))]);
  }
  function activeHash() {
    if (!ctx) return "#/";
    if (ctx.q) return "#/search/" + encodeURIComponent(ctx.q);
    if (ctx.label) return "#/label/" + encodeURIComponent(ctx.label);
    if (ctx.sender) return "#/sender/" + ctx.sender;
    if (ctx.mailbox) return agentHref(ctx.mailbox);
    return ctx.view === "inbox" ? "#/" : "#/v/" + ctx.view;
  }

  // ---- list ----
  function ctxTitle() {
    if (ctx.q) return [`Search: ${ctx.q}`, ""];
    if (ctx.label) return [ctx.label, "Label"];
    if (ctx.sender) { const s = senderById(ctx.sender); return [s ? `${s.emoji ? s.emoji + " " : ""}${s.name}` : "Sender", "Sender"]; }
    if (ctx.mailbox) return [boxLabel(ctx.mailbox), "Agent"];
    return [viewName(ctx.view), ""];
  }
  function drawHead() {
    const [t, kind] = ctxTitle();
    title.textContent = t;
    const c = state.counts;
    writeBtn.hidden = !ctx.mailbox || !mailboxByName(ctx.mailbox);
    sub.title = ctx.mailbox ? mailboxByName(ctx.mailbox)?.description || "" : "";
    sub.textContent = ctx.mailbox ? `${ctx.mailbox}@agents · ${plural(items.length, "thread")}${done ? "" : "+"}`
      : ctx.q || ctx.label || ctx.sender ? (kind ? kind + " · " : "") + plural(items.length, "mail") + (done ? "" : "+")
      : ctx.view === "inbox" ? (c.unread ? `${c.unread} unread` : "All read")
      : ctx.view === "needs" ? (c.needs ? `${c.needs} waiting` : "Nothing waiting") : "";
  }
  function query(before) {
    return api.qs({ view: ctx.view, mailbox: ctx.mailbox, label: ctx.label, sender: ctx.sender, q: ctx.q, limit: PAGE, before });
  }
  async function loadList(keepScroll) {
    const mine = ++listSeq; loading = true;
    if (!keepScroll) { rows.replaceChildren(h("div", { class: "l-note dim" }, "Loading…")); scroller.scrollTop = 0; }
    try {
      const r = await api.get("/mails" + query());
      if (mine !== listSeq) return;
      items = r.mails || []; done = items.length < PAGE;
      setCounts(r.counts);
      rowsById.clear(); rows.replaceChildren(...items.map(row));
      sel.forEach((id) => { if (!items.some((m) => m.id === id)) sel.delete(id); });
      cursor = Math.min(cursor, items.length - 1);
      if (rd) cursor = Math.max(cursor, items.findIndex((m) => m.id === rd.id));
      markCursor(false); empty(); drawHead(); drawBulk();
      if (!rd) placeholder();
    } catch (e) {
      if (mine !== listSeq) return;
      rows.replaceChildren(h("div", { class: "l-note" }, h("p", {}, "Can't load the mails."), h("p", { class: "dim small" }, e.message), h("button", { class: "btn small", onclick: () => loadList() }, "Try again")));
    } finally { if (mine === listSeq) loading = false; }
  }
  async function more() {
    if (loading || done || !items.length) return;
    const mine = listSeq; loading = true;
    try {
      const r = await api.get("/mails" + query(items[items.length - 1].id));
      if (mine !== listSeq) return;
      const fresh = (r.mails || []).filter((m) => !rowsById.has(m.id));
      done = (r.mails || []).length < PAGE;
      items.push(...fresh); rows.append(...fresh.map(row)); drawHead();
    } catch { done = true; } finally { if (mine === listSeq) loading = false; }
  }
  function empty() {
    rows.querySelector(".l-empty")?.remove();
    if (items.length) return;
    const text = ctx.q ? ["No mail matches", "Try fewer words, a sender name or a label."]
      : ctx.mailbox ? [`Nothing with ${boxLabel(ctx.mailbox)} yet`, "Press Write to send it your first mail. Its answers show up here."]
      : ({ inbox: ["Inbox zero", "New mail from your agents, watchers and apps lands here."], needs: ["Nothing needs you", "When an agent asks something, or a mail is urgent, it shows up here."],
        starred: ["No starred mail", "Press s on a mail to keep it here."], snoozed: ["Nothing snoozed", "Snoozed mail comes back to the inbox on time."],
        archive: ["Archive is empty", ""], sent: ["No replies yet", "Your answers to agents show up here."], trash: ["Trash is empty", "Mail in Trash is deleted for good after a while."] })[ctx.view] || ["No mail here", ""];
    rows.replaceChildren(h("div", { class: "l-empty" }, h("img", { src: "icon-plain.svg", alt: "", width: 36, height: 36 }), h("h2", {}, text[0]), text[1] ? h("p", { class: "dim" }, text[1]) : null));
  }

  // ---- rows ----
  function row(m) {
    const r = el("t-row");
    r.dataset.id = m.id;
    r.querySelector(".sel").addEventListener("click", (e) => { e.stopPropagation(); pick(m.id, e.currentTarget.checked, e.shiftKey); });
    r.querySelector(".pick").addEventListener("click", (e) => e.stopPropagation());
    r.addEventListener("click", (e) => {
      if (e.target.closest("a") && (e.metaKey || e.ctrlKey)) return;   // let ⌘-click open a tab
      e.preventDefault();
      cursor = items.findIndex((x) => x.id === m.id); markCursor(false);
      openMail(m.id);
    });
    fill(r, m);
    rowsById.set(m.id, r);
    return r;
  }
  function fill(r, m) {
    r.classList.toggle("unread", !m.read_at && m.from?.kind !== "user");
    r.classList.toggle("is-open", rd?.id === m.id);
    r.setAttribute("aria-selected", rd?.id === m.id ? "true" : "false");
    r.querySelector(".sel").checked = sel.has(m.id);
    r.classList.toggle("picked", sel.has(m.id));
    const t = r.querySelector(".tile"); t.className = "tile"; fillTile(t, m.from);
    r.querySelector(".who").textContent = m.from?.kind === "user" && m.to_mailbox && !ctx?.mailbox ? `You → ${boxLabel(m.to_mailbox)}` : fromName(m);
    r.querySelector(".kind").replaceChildren(kindTag(m.from?.kind) || "");
    const threaded = m.thread_count > 1;
    r.querySelector(".cnt").textContent = threaded ? String(m.thread_count) : m.count > 1 ? `×${m.count}` : "";
    r.querySelector(".cnt").title = threaded ? `${m.thread_count} mails in this thread` : m.count > 1 ? `Sent ${m.count} times` : "";
    r.querySelector(".cnt").classList.toggle("tcount", threaded);
    const flags = r.querySelector(".flags");
    flags.replaceChildren(...[m.attachments?.length ? h("span", { class: "fl", title: plural(m.attachments.length, "attachment") }, clipIcon()) : null,
      m.starred ? h("span", { class: "fl star", title: "Starred" }, icon("star", 13, true)) : null].filter(Boolean));
    const tm = r.querySelector(".t"); tm.dateTime = m.updated_at || m.created_at; tm.textContent = rel(m.updated_at || m.created_at); tm.title = when(m.updated_at || m.created_at);
    r.querySelector(".pri").replaceChildren(priorityEl(m.priority) || "");
    const a = r.querySelector(".subj"); a.textContent = m.subject || "(no subject)"; a.href = "#/m/" + m.id;
    r.querySelector(".pv").textContent = summaryOf(m);
    r.querySelector(".pv").classList.toggle("ai", !!m.ai?.summary);
    const tags = r.querySelector(".m-tags");
    tags.replaceChildren(...[
      m.needs_reply && !m.replied ? h("span", { class: "need-tag" }, "Needs reply") : null,
      m.replied && m.needs_reply ? h("span", { class: "done-tag" }, "Replied") : null,
      ...(m.labels || []).map((l) => h("span", { class: "ltag" }, l)),
    ].filter(Boolean));
    tags.hidden = !tags.childElementCount;
  }
  function upsert(m, { top = false, slide = false } = {}) {
    const i = items.findIndex((x) => x.id === m.id), f = fits(m, ctx);
    if (f === false) { if (i >= 0) remove([m.id]); return; }
    if (i >= 0 && !top) { items[i] = m; fill(rowsById.get(m.id), m); return; }
    if (i >= 0) { items.splice(i, 1); rowsById.get(m.id)?.remove(); rowsById.delete(m.id); }
    else if (f === null) return;   // a search list: don't guess
    items.unshift(m);
    rows.querySelector(".l-empty")?.remove();
    const r = row(m);
    if (slide) r.classList.add("enter");
    rows.prepend(r);
    if (cursor >= 0) cursor++;
    drawHead();
  }
  function remove(ids) {
    const openGone = rd && ids.includes(rd.id);
    let nextId = null;
    if (openGone) { const i = items.findIndex((m) => m.id === rd.id); nextId = items[i + 1]?.id ?? items[i - 1]?.id ?? null; }
    for (const id of ids) {
      const i = items.findIndex((m) => m.id === id);
      if (i < 0) continue;
      items.splice(i, 1); rowsById.get(id)?.remove(); rowsById.delete(id); sel.delete(id);
      if (cursor > i || cursor >= items.length) cursor = Math.max(-1, cursor - 1);
    }
    markCursor(false); empty(); drawHead(); drawBulk();
    if (openGone) { if (nextId && wide()) openMail(nextId, true); else closeReader(); }
  }
  function markCursor(scroll = true) {
    rows.querySelectorAll(".mrow.cursor").forEach((r) => r.classList.remove("cursor"));
    const m = items[cursor]; if (!m) return;
    const r = rowsById.get(m.id); r?.classList.add("cursor");
    if (scroll) r?.scrollIntoView({ block: "nearest" });
  }

  // ---- selection + bulk ----
  function pick(id, on, range) {
    if (range && lastClicked != null) {
      const a = items.findIndex((m) => m.id === lastClicked), b = items.findIndex((m) => m.id === id);
      if (a >= 0 && b >= 0) for (const m of items.slice(Math.min(a, b), Math.max(a, b) + 1)) on ? sel.add(m.id) : sel.delete(m.id);
    }
    on ? sel.add(id) : sel.delete(id);
    lastClicked = id;
    items.forEach((m) => { const r = rowsById.get(m.id); if (r) { r.querySelector(".sel").checked = sel.has(m.id); r.classList.toggle("picked", sel.has(m.id)); } });
    drawBulk();
  }
  all.addEventListener("change", () => { if (all.checked) items.forEach((m) => sel.add(m.id)); else sel.clear(); items.forEach((m) => fill(rowsById.get(m.id), m)); drawBulk(); });
  function drawBulk() {
    const n = sel.size;
    all.checked = n > 0 && n === items.length; all.indeterminate = n > 0 && n < items.length;
    bulkBar.hidden = !n; head.classList.toggle("has-sel", n > 0);
    if (!n) return;
    const b = (label, ic, run, cls = "") => h("button", { type: "button", class: "tb " + cls, title: label, onclick: run }, icon(ic), h("span", {}, label));
    const trash = ctx.view === "trash";
    bulkBar.replaceChildren(h("strong", { class: "n-sel" }, `${n} selected`),
      trash ? [b("Restore", "restore", () => many("restore")), b("Delete forever", "bin", () => many("forever"), "bad")]
        : [b("Read", "read", () => many("read")), b("Unread", "unread", () => many("unread")),
          b(ctx.view === "archive" ? "To Inbox" : "Archive", ctx.view === "archive" ? "restore" : "archive", () => many(ctx.view === "archive" ? "unarchive" : "archive")),
          b("Star", "star", () => many("star")), b("Trash", "bin", () => many("trash"))],
      h("span", { class: "grow" }), iconBtn("x", "Clear selection", () => { sel.clear(); items.forEach((m) => fill(rowsById.get(m.id), m)); drawBulk(); }));
  }
  async function many(action) {
    const ids = [...sel];
    if (!ids.length) return;
    ids.forEach((id) => recent.set(id, Date.now()));
    try {
      if (action === "restore") { for (const id of ids) await restoreMail(id); remove(ids); toast(`Restored ${plural(ids.length, "mail")}`, "good"); return; }
      if (action === "forever") {
        confirmBox("Delete for good?", `${plural(ids.length, "mail")} will be deleted for good. This can't be undone.`, "Delete forever", async () => { for (const id of ids) await deleteForever(id); remove(ids); });
        return;
      }
      await bulk(ids, action);
      const now = new Date().toISOString();
      const change = { read: { read_at: now }, unread: { read_at: null }, archive: { archived: true }, unarchive: { archived: false }, star: { starred: true }, unstar: { starred: false }, trash: { trashed_at: now } }[action];
      const gone = [];
      for (const id of ids) {
        const i = items.findIndex((m) => m.id === id); if (i < 0) continue;
        const m = { ...items[i], ...change };
        if (action === "read" && items[i].read_at) m.read_at = items[i].read_at;
        if (fits(m, ctx) === false) gone.push(id); else { items[i] = m; fill(rowsById.get(id), m); }
      }
      sel.clear(); items.forEach((m) => fill(rowsById.get(m.id), m)); remove(gone); drawBulk();
      if (action === "archive" || action === "trash") toast(`${action === "archive" ? "Archived" : "Moved to Trash"}: ${plural(ids.length, "mail")}`, "good", { label: "Undo", run: async () => {
        try { if (action === "archive") await bulk(ids, "unarchive"); else for (const id of ids) await restoreMail(id); loadList(true); } catch (e) { oops(e); }
      } });
      if (rd && ids.includes(rd.id)) rd.refresh();
    } catch (e) { oops(e); }
  }

  // ---- reading ----
  function openMail(id, replace = false) {
    const hash = "#/m/" + id;
    if (location.hash === hash) showMail(id);
    else if (replace) { history.replaceState(null, "", hash); showMail(id); }
    else location.hash = hash;
  }
  function showMail(id) {
    id = Number(id);
    if (rd?.id === id) { root.dataset.open = "1"; return; }
    rd?.dispose();
    rd = reader(readPane, id, {
      act, narrow: () => !wide(), close: closeReader,
      updated: (m) => { const i = items.findIndex((x) => x.id === m.id); if (i >= 0) upsert(m); },
    });
    root.dataset.open = "1";
    items.forEach((m) => { const r = rowsById.get(m.id); if (r) { r.classList.toggle("is-open", m.id === id); r.setAttribute("aria-selected", m.id === id ? "true" : "false"); } });
    const i = items.findIndex((m) => m.id === id);
    if (i >= 0) { cursor = i; markCursor(); }
  }
  function placeholder() {
    readPane.replaceChildren(h("div", { class: "r-none" }, h("img", { src: "icon-plain.svg", alt: "", width: 40, height: 40 }),
      h("p", {}, items.length ? "Pick a mail to read it." : "Nothing to read here."),
      h("p", { class: "dim small keys" }, h("kbd", {}, "j"), h("kbd", {}, "k"), " move  ", h("kbd", {}, "o"), " open  ", h("kbd", {}, "e"), " archive  ", h("kbd", {}, "r"), " reply  ", h("kbd", {}, "⌘K"), " jump")));
  }
  function closeReader() {
    rd?.dispose(); rd = null; root.dataset.open = "0"; placeholder();
    rows.querySelectorAll(".is-open").forEach((r) => { r.classList.remove("is-open"); r.setAttribute("aria-selected", "false"); });
    if (location.hash.startsWith("#/m/")) location.hash = state.lastList || "#/";
  }

  // One action on one mail (from the reader toolbar or a key).
  async function act(name, m, anchor, extra) {
    if (!m) return;
    recent.set(m.id, Date.now());
    try {
      if (name === "archive") {
        const nm = await patchMail(m.id, { archived: !m.archived }); upsert(nm); rd?.set(nm); refreshCounts();
        toast(nm.archived ? "Archived" : "Moved to Inbox", "good", { label: "Undo", run: async () => { try { upsert(await patchMail(m.id, { archived: m.archived }), { top: true }); refreshCounts(); } catch (e) { oops(e); } } });
      } else if (name === "star") { const nm = await patchMail(m.id, { starred: !m.starred }); upsert(nm); rd?.set(nm); refreshCounts(); }
      else if (name === "unread") {
        const nm = await patchMail(m.id, { read: false }); upsert(nm); refreshCounts();
        if (rd?.id === m.id) closeReader();
      } else if (name === "read") { const nm = await patchMail(m.id, { read: true }); upsert(nm); refreshCounts(); }
      else if (name === "trash") {
        await trashMail(m.id); remove([m.id]);
        toast("Moved to Trash", "good", { label: "Undo", run: async () => { try { upsert(await restoreMail(m.id), { top: true }); } catch (e) { oops(e); } } });
      } else if (name === "restore") { await restoreMail(m.id); remove([m.id]); toast("Restored", "good"); }
      else if (name === "forever") confirmBox("Delete for good?", "This mail will be deleted for good. This can't be undone.", "Delete forever", async () => { await deleteForever(m.id); remove([m.id]); if (rd?.id === m.id) closeReader(); });
      else if (name === "snooze") { const nm = await snooze(m, extra); if (nm) { upsert(nm); if (fits(nm, ctx) !== false) rd?.set(nm); } }
    } catch (e) { oops(e); }
  }

  // ---- live ----
  // a mailbox list has one row per thread, so any change in it is easiest to show by loading the list again
  let reloadTimer = null;
  const reloadSoon = () => { clearTimeout(reloadTimer); reloadTimer = setTimeout(() => loadList(true), 300); };
  async function refetch(ids) {
    for (const id of ids) {
      try {
        const r = await api.get(`/mails/${id}`);
        upsert(r.mail);
      } catch (e) { if (e.status === 404) remove([id]); }
    }
  }
  const offs = [
    on((type, d) => {
      if (type === "counts") { drawIdx(); drawHead(); }
      else if (type === "labels" || type === "mailboxes") { drawIdx(); if (ctx) drawHead(); }
      else if (ctx?.mailbox && (type === "mail" || type === "changed")) {
        if (type === "mail" ? d.mail.mailbox === ctx.mailbox : d.some((id) => !(recent.get(id) > Date.now() - 3000))) reloadSoon();
        if (rd && (type === "changed" || rd.hasThread(d.mail.thread_id))) rd.refresh();
      }
      else if (type === "senders") { items.forEach((m) => fill(rowsById.get(m.id), m)); if (ctx?.sender) drawHead(); }
      else if (type === "mail") {
        const m = d.mail;
        if (d.new !== false) upsert(m, { top: true, slide: true });
        else upsert(m, { top: true });
        if (rd && (rd.id === m.id || rd.hasThread(m.thread_id))) rd.refresh();
      } else if (type === "poll") { if (!rowsById.has(d.id)) upsert(d, { top: true, slide: true }); }
      else if (type === "changed") {
        const now = Date.now();
        const ids = d.filter((id) => !(recent.get(id) > now - 3000));
        if (rd && d.includes(rd.id) && !(recent.get(rd.id) > now - 3000)) rd.refresh();
        const mineIds = ids.filter((id) => rowsById.has(id));
        if (ids.length > 8) loadList(true);
        else if (ctx && fits({}, ctx) !== null && ids.some((id) => !rowsById.has(id))) refetch(ids);   // may now belong here (e.g. restored)
        else refetch(mineIds);
      } else if (type === "mail-updated") { if (rowsById.has(d.id)) upsert(d); }
      else if (type === "removed") remove(d);
    }),
  ];
  const onResize = () => { if (rd && wide() !== rd._wide) { rd._wide = wide(); rd.refresh(); } };
  addEventListener("resize", onResize);

  // ---- keys ----
  function target() { return rd?.mail || items[cursor] || null; }
  function keys(e) {
    const k = e.key;
    const move = (d) => {
      if (!items.length) return;
      cursor = Math.max(0, Math.min(items.length - 1, (cursor < 0 && d < 0 ? 0 : cursor) + d));
      markCursor();
      if (rd && wide()) openMail(items[cursor].id, true);
    };
    if (k === "j" || k === "ArrowDown") { e.preventDefault(); move(1); }
    else if (k === "k" || k === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (k === "Enter" || k === "o") { if (items[cursor]) { e.preventDefault(); openMail(items[cursor].id); } }
    else if (k === "x") { const m = items[cursor]; if (m) pick(m.id, !sel.has(m.id)); }
    else if (k === "e") { if (sel.size) many(ctx.view === "archive" ? "unarchive" : "archive"); else act("archive", target()); }
    else if (k === "s") { if (sel.size) many("star"); else act("star", target()); }
    else if (k === "#") { if (sel.size) many(ctx.view === "trash" ? "forever" : "trash"); else { const m = target(); if (m) act(m.trashed_at ? "forever" : "trash", m); } }
    else if (k === "u") { if (sel.size) many("unread"); else act("unread", target()); }
    else if (k === "r") {
      e.preventDefault();
      if (rd) rd.focusReply();
      else if (items[cursor]) { openMail(items[cursor].id); setTimeout(() => rd?.focusReply(), 350); }
    } else if (k === "Escape") {
      if (sel.size) { sel.clear(); items.forEach((m) => fill(rowsById.get(m.id), m)); drawBulk(); }
      else if (rd) closeReader();
    } else if (k === "l" && rd?.mail) copy(`${location.origin}/app/#/m/${rd.id}`, "Link copied");
    else return false;
    return true;
  }

  // ---- routing inside the page ----
  function update(route) {
    if (route.open) {
      if (!ctx) { ctx = ctxFromHash(state.lastList); drawIdx(); loadList(); }
      showMail(route.open);
      return;
    }
    if (!sameCtx(ctx, route.ctx)) {
      ctx = route.ctx; sel.clear(); cursor = -1; drawIdx(); drawHead(); drawBulk(); loadList();
    } else drawIdx();
    if (rd) { rd.dispose(); rd = null; rows.querySelectorAll(".is-open").forEach((r) => r.classList.remove("is-open")); }
    root.dataset.open = "0"; placeholder();
  }
  placeholder();

  return {
    kind: "mail", update, keys,
    dispose() { io.disconnect(); offs.forEach((f) => f()); rd?.dispose(); clearTimeout(reloadTimer); removeEventListener("resize", onResize); },
  };
}

export function ctxFromHash(hash) {
  const p = (hash || "#/").replace(/^#/, "");
  let m;
  if ((m = p.match(/^\/v\/(\w+)$/))) return { view: m[1] };
  if ((m = p.match(/^\/label\/(.+)$/))) return { view: "all", label: decodeURIComponent(m[1]) };
  if ((m = p.match(/^\/sender\/(\d+)$/))) return { view: "all", sender: m[1] };
  if ((m = p.match(/^\/search\/(.+)$/))) return { view: "all", q: decodeURIComponent(m[1]) };
  if ((m = p.match(/^\/agent\/(.+)$/))) return { view: "mailbox", mailbox: decodeURIComponent(m[1]) };
  return { view: "inbox" };
}
