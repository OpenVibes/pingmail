// Senders screen (#/senders): per-sender emoji, notify threshold, and mute toggle.
import * as api from "../api.js";
import { h, toggle, select, toast, oops, ago, when, plural } from "../ui.js";
import { loadSenders } from "../store.js";
import { kindTag } from "../parts.js";

const NOTIFY_OPTS = [
  ["urgent", "Urgent only"],
  ["high", "High & urgent"],
  ["normal", "Normal & above"],
  ["low", "All (low & above)"],
  ["never", "Never"],
];

export async function sendersPage(main) {
  let alive = true;
  const list = h("div", { class: "panel" }, h("p", { class: "dim" }, "Loading…"));
  const page = h("div", { class: "page narrow" },
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, "Senders"), h("p", { class: "dim" }, "Every agent, watcher and app that has mailed you. Muted senders go straight to Archive and never notify."))),
    list);
  main.replaceChildren(page);

  async function load() {
    let senders;
    try { senders = (await api.get("/senders")).senders || []; } catch (e) {
      if (!alive) return;
      list.replaceChildren(h("p", { class: "err" }, e.message), h("div", { class: "row" }, h("button", { class: "btn small", onclick: load }, "Try again")));
      return;
    }
    if (!alive) return;
    if (!senders.length) {
      list.replaceChildren(h("div", { class: "empty" },
        h("h2", {}, "No senders yet"),
        h("p", {}, "Senders show up here automatically the first time an agent, watcher, or script sends you a mail.")));
      return;
    }
    list.replaceChildren(h("ul", { class: "sender-rows" }, senders.map((s) => senderRow(s))));
  }

  function senderRow(s) {
    const tile = h("span", { class: "tile l" + (s.emoji ? " emoji" : ""), "aria-hidden": "true" },
      s.emoji || ((s.name || "?").replace(/[^\p{L}\p{N}]/gu, "")[0] || "?").toUpperCase());

    const save = async (body, okMsg) => {
      try {
        const r = await api.patch(`/senders/${s.id}`, body);
        Object.assign(s, r.sender);
        loadSenders().catch(() => {});
        if (okMsg) toast(okMsg, "good");
      } catch (e) { oops(e); load(); }
    };

    const emojiIn = h("input", {
      type: "text", class: "emoji-in", value: s.emoji || "", placeholder: "Emoji", maxlength: 8,
      "aria-label": `Emoji for ${s.name}`,
      title: "Optional emoji shown next to this sender",
    });
    const commitEmoji = () => {
      const v = emojiIn.value.trim();
      if (v === (s.emoji || "")) return;
      tile.textContent = v || ((s.name || "?").replace(/[^\p{L}\p{N}]/gu, "")[0] || "?").toUpperCase();
      tile.classList.toggle("emoji", !!v);
      save({ emoji: v }, v ? `Updated icon for ${s.name}` : `Cleared icon for ${s.name}`);
    };
    emojiIn.addEventListener("blur", commitEmoji);
    emojiIn.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); emojiIn.blur(); } });

    const notifySel = select(NOTIFY_OPTS, s.notify || "high", (v) => save({ notify: v }), `Notify from for ${s.name}`);
    notifySel.className = "notify-sel";

    const muteSw = toggle(!!s.muted, (checked) => {
      li.classList.toggle("is-muted", checked);
      save({ muted: checked }, checked ? `Muted ${s.name}` : `Unmuted ${s.name}`);
    }, `Mute ${s.name}`);

    const li = h("li", { class: "s-row" + (s.muted ? " is-muted" : "") },
      tile,
      h("div", { class: "s-info" },
        h("div", { class: "s-name" },
          h("a", { href: "#/sender/" + s.id }, s.name),
          kindTag(s.kind),
          s.muted ? h("span", { class: "ltag" }, "muted") : null),
        h("div", { class: "dim small" },
          plural(s.count || 0, "mail"),
          s.last_at ? [" · last ", h("time", { datetime: s.last_at, title: when(s.last_at) }, ago(s.last_at))] : "")),
      h("div", { class: "s-ctrls" },
        h("label", { class: "s-ctrl" }, h("span", { class: "dim small" }, "Emoji"), emojiIn),
        h("label", { class: "s-ctrl" }, h("span", { class: "dim small" }, "Notify from"), notifySel),
        h("label", { class: "s-ctrl s-mute" }, h("span", { class: "dim small" }, "Mute"), muteSw)));
    return li;
  }

  load();
  return () => { alive = false; };
}
