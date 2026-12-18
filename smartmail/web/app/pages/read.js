// The reading pane (also the full mail page on narrow screens): header, summary, body, links, attachments,
// the thread, quick choices and the reply box.
import * as api from "../api.js";
import { h, icon, iconBtn, timeEl, when, rel, bytes, copy, toast, oops, ago } from "../ui.js";
import { state, loadLabels, mailboxByName, boxLabel } from "../store.js";
import { renderMarkdown, safeUrl } from "../md.js";
import { tile, kindTag, priorityEl, PRIORITIES, priorityMenu, patchMail, bulk, fromName, isSnoozed, snoozeMenu, refreshCounts } from "../parts.js";

const drafts = new Map();   // mail id → unsent reply text
const IMG = /^image\/(png|jpe?g|gif|webp)$/;

function attachmentsEl(list) {
  if (!list?.length) return null;
  const imgs = list.filter((a) => IMG.test(a.type)), files = list.filter((a) => !IMG.test(a.type));
  return h("section", { class: "r-att", "aria-label": "Attachments" },
    imgs.length ? h("div", { class: "att-imgs" }, imgs.map((a) => h("figure", {},
      h("a", { href: api.attachmentUrl(a.id), target: "_blank", rel: "noopener" }, h("img", { src: api.attachmentUrl(a.id), alt: a.name, loading: "lazy" })),
      h("figcaption", {}, h("span", { class: "nm" }, a.name), h("span", { class: "dim" }, bytes(a.size)))))) : null,
    files.map((a) => h("a", { class: "att-file", href: api.attachmentUrl(a.id) + "?download=1", download: a.name },
      icon("file", 18), h("span", { class: "nm" }, a.name), h("span", { class: "dim small" }, `${a.type || "file"} · ${bytes(a.size)}`), icon("dl", 16))));
}
function linksEl(links) {
  const ok = (links || []).map((l) => ({ ...l, url: safeUrl(l.url) })).filter((l) => l.url && /^https?:/i.test(l.url));
  if (!ok.length) return null;
  return h("section", { class: "r-links", "aria-label": "Links" }, ok.map((l) => h("a", { href: l.url, target: "_blank", rel: "noopener noreferrer" },
    icon("ext", 15), h("span", { class: "lbl" }, l.label || l.url), l.label ? h("span", { class: "mono dim url" }, l.url) : null)));
}

// One thread entry: collapsed (a line) or open (the body).
function threadItem(m, open) {
  const body = h("div", { class: "t-body" });
  const fill = () => { if (!body.childElementCount) body.append(renderMarkdown(m.body || m.preview || ""), linksEl(m.links) || "", attachmentsEl(m.attachments) || ""); };
  const box = h("div", { class: "t-item" + (m.from?.kind === "user" ? " mine" : ""), "data-open": open ? "1" : "0" });
  const head = h("button", { type: "button", class: "t-head", "aria-expanded": open ? "true" : "false", onclick: () => {
    const o = box.dataset.open !== "1"; box.dataset.open = o ? "1" : "0"; head.setAttribute("aria-expanded", o); if (o) fill();
  } }, tile(m.from, "s"), h("span", { class: "t-who" }, fromName(m)), h("span", { class: "t-pv" }, m.from?.kind === "user" ? (m.preview || m.body || "") : (m.subject || m.preview || "")), timeEl(m.created_at));
  box.append(head, body);
  if (open) fill();
  return box;
}

export function reader(host, id, hooks) {
  let mail = null, thread = [], alive = true, seq = 0;
  const root = h("article", { class: "reader", "aria-label": "Mail" });
  host.replaceChildren(root);
  root.append(h("div", { class: "r-loading dim" }, "Loading…"));

  async function load(markRead) {
    const mine = ++seq;
    let r;
    try { r = await api.get(`/mails/${id}`); } catch (e) {
      if (!alive || mine !== seq) return;
      root.replaceChildren(h("div", { class: "r-gone" }, h("h2", {}, e.status === 404 ? "This mail is gone" : "Can't open this mail"), h("p", { class: "dim" }, e.status === 404 ? "It may have been deleted for good." : e.message),
        hooks.narrow() ? h("button", { class: "btn", onclick: hooks.close }, "Back to the list") : null));
      return;
    }
    if (!alive || mine !== seq) return;
    mail = r.mail; thread = r.thread || [];
    draw();
    if (markRead && !mail.read_at && mail.from?.kind !== "user" && !mail.trashed_at) {
      try { mail = await patchMail(mail.id, { read: true }); refreshCounts(); } catch { /* not fatal */ }
    }
    // a mailbox thread reads like a chat: opening it reads every agent answer in it, not only the latest
    const unreadInThread = mail.mailbox && markRead ? thread.filter((t) => t.id !== mail.id && !t.read_at && t.from?.kind !== "user" && !t.trashed_at).map((t) => t.id) : [];
    if (unreadInThread.length) { try { await bulk(unreadInThread, "read"); } catch { /* not fatal */ } }
  }

  function saveDraft() { const t = root.querySelector(".reply-box textarea"); if (t && mail) { if (t.value.trim()) drafts.set(mail.id, t.value); else drafts.delete(mail.id); } }

  function draw() {
    saveDraft();
    const scroller = root.querySelector(".r-scroll"), top = scroller?.scrollTop || 0;
    const m = mail, inTrash = !!m.trashed_at;
    const act = (name) => (e) => hooks.act(name, mail, e?.currentTarget);
    const bar = h("div", { class: "r-bar", role: "toolbar", "aria-label": "Mail actions" },
      hooks.narrow() ? iconBtn("back", "Back to the list", hooks.close, "back-btn") : null,
      inTrash ? [
        h("button", { type: "button", class: "btn small", onclick: act("restore") }, icon("restore", 15), "Restore"),
        h("button", { type: "button", class: "btn small danger", onclick: act("forever") }, "Delete forever"),
      ] : [
        h("button", { type: "button", class: "tb", onclick: act("archive"), title: m.archived ? "Move to Inbox (e)" : "Archive (e)" }, icon(m.archived ? "restore" : "archive"), h("span", {}, m.archived ? "To Inbox" : "Archive")),
        h("button", { type: "button", class: "tb" + (m.starred ? " on" : ""), onclick: act("star"), title: "Star (s)", "aria-pressed": m.starred ? "true" : "false" }, icon("star", 16, m.starred), h("span", {}, m.starred ? "Starred" : "Star")),
        h("button", { type: "button", class: "tb", onclick: (e) => snoozeMenu(e.currentTarget, mail, (d) => hooks.act("snooze", mail, null, d)), title: "Snooze", "aria-haspopup": "menu" }, icon("clock"), h("span", {}, "Snooze")),
        h("button", { type: "button", class: "tb", onclick: act("unread"), title: "Mark unread (u)" }, icon("unread"), h("span", {}, "Unread")),
        h("button", { type: "button", class: "tb", onclick: act("trash"), title: "Move to Trash (#)" }, icon("bin"), h("span", {}, "Trash")),
      ],
      h("span", { class: "grow" }),
      iconBtn("link", "Copy link", () => copy(`${location.origin}/app/#/m/${m.id}`, "Link copied")));

    // header
    const prBtn = h("button", { type: "button", class: "pr-btn", "data-p": m.priority, title: `Priority set by ${({ sender: "the sender", ai: "the local model", rule: "a sender rule", user: "you" })[m.priority_source] || "the sender"}`, "aria-haspopup": "menu",
      onclick: (e) => priorityMenu(e.currentTarget, mail, (nm) => { mail = nm; draw(); hooks.updated(nm); }) },
      priorityEl(m.priority, true) || (PRIORITIES.find((x) => x[0] === m.priority) || [0, m.priority])[1], icon("down", 13));
    const head = h("header", { class: "r-head" },
      h("h1", { class: "r-subj" }, m.subject || "(no subject)"),
      h("div", { class: "r-meta" }, tile(m.from, "l"),
        h("div", { class: "r-from" },
          h("div", { class: "r-name" }, h("strong", {}, fromName(m)), kindTag(m.from?.kind),
            m.to_mailbox ? h("span", { class: "dim small" }, "to ", h("strong", {}, boxLabel(m.to_mailbox))) : null,
            m.from?.key_name ? h("span", { class: "dim small" }, "via ", h("span", { class: "mono" }, m.from.key_name)) : null),
          h("div", { class: "dim small" }, h("time", { datetime: m.created_at, title: when(m.created_at) }, when(m.created_at)),
            m.count > 1 ? ` · sent ${m.count} times, last ${ago(m.updated_at)}` : "",
            isSnoozed(m) ? ` · snoozed until ${when(m.snoozed_until)}` : "")),
        prBtn),
      m.mailbox ? h("a", { class: "box-chip", href: "#/agent/" + encodeURIComponent(m.mailbox), title: "Open this agent's mailbox" },
        icon("unread", 14), h("span", {}, "Conversation with ", h("strong", {}, boxLabel(m.mailbox))), h("span", { class: "mono dim" }, `${m.mailbox}@agents`)) : null,
      labelsEditor());

    const before = thread.filter((t) => t.id !== m.id && (Date.parse(t.created_at) < Date.parse(m.created_at) || (t.created_at === m.created_at && t.id < m.id)));
    const after = thread.filter((t) => t.id !== m.id && !before.includes(t));
    const lastReply = [...after].reverse().find((t) => t.from?.kind === "user");
    const summary = m.ai?.summary ? h("section", { class: "summary", "aria-label": "Summary" }, h("div", { class: "summary-h" }, "Summary · local model"), h("p", {}, m.ai.summary)) : null;

    const scroll = h("div", { class: "r-scroll" },
      head,
      before.length ? h("section", { class: "thread before", "aria-label": "Earlier in this thread" }, h("div", { class: "t-label" }, `Earlier in this thread · ${before.length}`), before.map((t) => threadItem(t, false))) : null,
      summary,
      h("div", { class: "r-body" }, renderMarkdown(m.body || "")),
      linksEl(m.links),
      attachmentsEl(m.attachments),
      m.source && (m.source.app || m.source.ref) ? h("div", { class: "r-source dim small" }, "Source ", h("span", { class: "mono" }, [m.source.app, m.source.ref].filter(Boolean).join(" · "))) : null,
      after.length ? h("section", { class: "thread after", "aria-label": "Later in this thread" }, after.map((t, i) => threadItem(t, i === after.length - 1))) : null,
      inTrash || (m.from?.kind === "user" && !(m.mailbox && mailboxByName(m.mailbox))) ? null : replyEl(lastReply));
    root.replaceChildren(bar, scroll);
    scroll.scrollTop = top;
  }

  function labelsEditor() {
    const m = mail, wrap = h("div", { class: "r-labels", "aria-label": "Labels" });
    const save = async (labels) => { try { mail = await patchMail(m.id, { labels }); draw(); hooks.updated(mail); loadLabels().catch(() => {}); } catch (e) { oops(e); } };
    (m.labels || []).forEach((l) => wrap.append(h("span", { class: "lchip" }, h("a", { href: "#/label/" + encodeURIComponent(l) }, l),
      h("button", { type: "button", class: "lx", "aria-label": `Remove label ${l}`, onclick: () => save(m.labels.filter((x) => x !== l)) }, icon("x", 12)))));
    const add = h("button", { type: "button", class: "ladd", onclick: () => {
      const dl = h("datalist", { id: "dl-labels" }, state.labels.map((l) => h("option", { value: l.name })));
      const inp = h("input", { class: "lin", list: "dl-labels", placeholder: "label", "aria-label": "New label", maxLength: 40 });
      const done = () => { const v = inp.value.trim().toLowerCase(); if (v && !(m.labels || []).includes(v)) save([...(m.labels || []), v]); else draw(); };
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); done(); } else if (e.key === "Escape") { e.stopPropagation(); draw(); } });
      inp.addEventListener("blur", () => setTimeout(() => { if (inp.isConnected) done(); }, 120));
      add.replaceWith(inp, dl); inp.focus();
    } }, icon("plus", 12), "Label");
    wrap.append(add);
    return wrap;
  }

  function replyEl(lastReply) {
    const m = mail, box = h("section", { class: "reply-box" + (m.needs_reply ? " needs" : ""), "aria-label": "Reply" });
    const agent = m.mailbox && mailboxByName(m.mailbox) ? boxLabel(m.mailbox) : "";
    // your own mail in a mailbox thread: add to the conversation through the mailbox instead of "replying to yourself"
    const viaBox = !!m.mailbox && m.from?.kind === "user";
    if (!viaBox && m.replied) box.append(h("div", { class: "replied" }, icon("check", 15), "Replied", lastReply ? [" · ", timeEl(lastReply.created_at, rel(lastReply.created_at))] : ""));
    else if (!viaBox && m.needs_reply) box.append(h("div", { class: "asks" }, h("span", { class: "need-tag" }, "Needs reply"), h("span", { class: "dim small" }, `${fromName(m)} is waiting for your answer.`)));
    if (agent) box.append(h("div", { class: "dim small" }, `Goes to ${agent}'s mailbox; the answer comes back in this thread.`));
    const send = async (body, btn) => {
      btn.disabled = true;
      try {
        if (viaBox) await api.post(`/mailboxes/${encodeURIComponent(m.mailbox)}/mails`, { thread_id: m.thread_id, body: body.text });
        else await api.post(`/mails/${m.id}/reply`, body);
        drafts.delete(m.id);
        toast(body.choice ? `Answered “${body.choice}”` : agent ? `Sent to ${agent}` : "Reply sent", "good");
        await load(false);
        hooks.updated(mail);
        refreshCounts();
      } catch (e) { oops(e); btn.disabled = false; }
    };
    if (m.needs_reply && !m.replied && m.choices?.length) {
      box.append(h("div", { class: "choices" }, m.choices.map((c) => h("button", { type: "button", class: "btn choice", onclick: (e) => send({ choice: c }, e.currentTarget) }, c))));
    }
    const ta = h("textarea", { rows: 3, placeholder: viaBox ? `Write more to ${agent}…` : m.needs_reply && !m.replied ? (m.choices?.length ? "Or write an answer…" : "Write your answer…") : agent ? `Write to ${agent}…` : "Write a reply…", "aria-label": "Reply text", maxLength: 20000 });
    ta.value = drafts.get(m.id) || "";
    const btn = h("button", { type: "submit", class: "btn primary small" }, icon("reply", 15), "Send");
    const form = h("form", { class: "reply-form", onsubmit: (e) => { e.preventDefault(); const t = ta.value.trim(); if (!t) { ta.focus(); return; } send({ text: t }, btn); } },
      ta, h("div", { class: "reply-foot" }, h("span", { class: "dim small" }, h("kbd", {}, navigator.platform?.startsWith("Mac") ? "⌘" : "Ctrl"), " ", h("kbd", {}, "Enter"), " to send"), btn));
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); form.requestSubmit(); } else if (e.key === "Escape") { e.stopPropagation(); ta.blur(); } });
    ta.addEventListener("input", () => { if (ta.value.trim()) drafts.set(m.id, ta.value); else drafts.delete(m.id); });
    box.append(form);
    return box;
  }

  load(true);
  return {
    get id() { return id; },
    get mail() { return mail; },
    refresh: () => load(false),
    set(m) { if (m && m.id === id) { mail = m; draw(); } },
    hasThread: (tid) => mail && (mail.thread_id === tid),
    focusReply() { const t = root.querySelector(".reply-box textarea"); if (t) { t.focus(); t.scrollIntoView({ block: "nearest" }); } },
    dispose() { saveDraft(); alive = false; },
  };
}
