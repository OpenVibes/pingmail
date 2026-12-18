// Settings screen (#/settings): AI status, account, notifications, AI access (API keys + snippets), activity, trash.
import * as api from "../api.js";
import { h, icon, field, toggle, select, dialog, confirmBox, copy, toast, oops, ago, when } from "../ui.js";
import { state, loadHealth, loadMailboxes, notifyWanted, setNotifyWanted } from "../store.js";
import { fromName, restoreMail, deleteForever, refreshCounts } from "../parts.js";

const panel = (id, title, ...kids) => h("section", { class: "panel set", id: "s-" + id }, h("h2", {}, title), ...kids);

function codeBlock(text, multi = false) {
  return h("div", { class: "code" + (multi ? " multi" : "") },
    multi ? h("pre", { class: "mono" }, h("code", {}, text)) : h("code", { class: "mono" }, text),
    h("button", { class: "btn small", type: "button", onclick: () => copy(text, "Copied") }, icon("copy", 14), "Copy"));
}

function snippets(key) {
  const origin = location.origin;
  const claude = `claude mcp add --transport http smartmail ${origin}/mcp --header "Authorization: Bearer ${key}"`;
  const codex = `[mcp_servers.smartmail]\nurl = "${origin}/mcp"\nhttp_headers = { Authorization = "Bearer ${key}" }`;
  const gemini = JSON.stringify({
    mcpServers: {
      smartmail: {
        httpUrl: `${origin}/mcp`,
        headers: { Authorization: `Bearer ${key}` },
      },
    },
  }, null, 2);
  const curl = `echo "Backup finished, 12 GB" | curl -s -H "Authorization: Bearer ${key}" --data-binary @- "${origin}/api/v1/send?subject=Backup%20done&priority=low"`;
  return { claude, codex, gemini, curl };
}

function snippetsBox(key) {
  const s = snippets(key);
  return h("div", { class: "stack snips" },
    h("div", { class: "stack-xs" }, h("div", { class: "small dim" }, "Claude Code (MCP)"), codeBlock(s.claude)),
    h("div", { class: "stack-xs" }, h("div", { class: "small dim" }, "Codex (", h("span", { class: "mono" }, "~/.codex/config.toml"), ")"), codeBlock(s.codex, true)),
    h("div", { class: "stack-xs" }, h("div", { class: "small dim" }, "Gemini (", h("span", { class: "mono" }, "~/.gemini/settings.json"), ")"), codeBlock(s.gemini, true)),
    h("div", { class: "stack-xs" }, h("div", { class: "small dim" }, "Shell / scripts (plain send with ", h("span", { class: "mono" }, "curl"), ")"), codeBlock(s.curl)));
}

const NOTIFY_OPTS = [
  ["urgent", "Urgent only"],
  ["high", "High & urgent"],
  ["normal", "Normal & above"],
  ["low", "All (low & above)"],
  ["never", "Never"],
];

const SCOPE_OPTS = [
  ["send", "send — send mails, ask questions, read replies to its own mails, ping watchers"],
  ["full", "full — complete access to your mailbox and watchers"],
  ["read", "read — read-only access (GET routes and list/read tools)"],
];

export async function settingsPage(main, params) {
  let alive = true;
  const me = state.me;
  const body = h("div", { class: "stack-lg" });
  const healthPill = h("span", { class: "st-inline dim small" }, h("span", { class: "dot" }), "Checking local model…");

  main.replaceChildren(h("div", { class: "page narrow" },
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, "Settings"), h("p", { class: "dim" }, "Account, notifications, API keys for your agents, activity and trash.")),
      healthPill),
    body));

  // ---- Server / local AI health ----
  loadHealth().then((hl) => {
    if (!alive) return;
    if (!hl) { healthPill.replaceChildren(h("span", { class: "dot" }), "Server status unavailable"); return; }
    const map = {
      ready: ["ok", "Local model ready"],
      off: ["", "Off"],
      unreachable: ["warn", "Ollama not reachable"],
    };
    const [cls, label] = map[hl.ai] || ["", hl.ai || "Off"];
    healthPill.className = "st-inline small " + (cls || "dim");
    healthPill.replaceChildren(h("span", { class: "dot" }), "Local AI: ", h("strong", {}, label));
  });

  // ---- Account ----
  const nameIn = h("input", { type: "text", value: me.name || "", required: true, maxlength: 80, autocomplete: "name" });
  const nameForm = h("form", { class: "row-inline slim", onsubmit: async (e) => {
    e.preventDefault();
    const v = nameIn.value.trim();
    if (!v) return;
    try {
      const r = await api.patch("/auth/me", { name: v });
      state.me = r.user;
      toast("Name updated", "good");
    } catch (x) { oops(x); }
  } }, nameIn, h("button", { class: "btn", type: "submit" }, "Save"));

  const cur = h("input", { type: "password", autocomplete: "current-password", required: true });
  const nw = h("input", { type: "password", autocomplete: "new-password", required: true, minlength: 10 });
  const perr = h("p", { class: "err", role: "alert" });
  const account = panel("account", "Account",
    h("dl", { class: "kv" },
      h("dt", {}, "Email"), h("dd", {}, me.email),
      h("dt", {}, "Role"), h("dd", {}, me.role === "owner" ? "Owner" : "Member")),
    field("Display name", nameForm),
    h("form", { class: "stack slim", onsubmit: async (e) => {
      e.preventDefault(); perr.textContent = "";
      try {
        await api.post("/auth/password", { current: cur.value, new: nw.value });
        cur.value = nw.value = "";
        toast("Password changed. Other sessions were signed out.", "good");
      } catch (x) { perr.textContent = x.message; }
    } },
      h("h3", {}, "Change password"),
      field("Current password", cur),
      field("New password", nw, "At least 10 characters."),
      perr,
      h("div", { class: "row" }, h("button", { class: "btn", type: "submit" }, "Change password"))),
    h("div", { class: "row" },
      h("button", { class: "btn", type: "button", onclick: async () => { try { await api.post("/auth/logout"); } catch { /* already out */ } location.reload(); } }, "Sign out"),
      h("button", { class: "btn danger", type: "button", onclick: () => confirmBox("Sign out everywhere?", "Every browser session and every API key of your account stops working immediately.", "Sign out everywhere", async () => { await api.post("/auth/logout-all"); location.reload(); }) }, "Sign out everywhere")));

  // ---- Notifications ----
  const notifBox = h("div", { class: "stack" }, h("p", { class: "dim" }, "Loading…"));
  const browserBox = h("div", { class: "brow-note" });
  function drawBrowserNote() {
    if (!("Notification" in window)) {
      browserBox.replaceChildren(h("p", { class: "dim small" }, "Browser notifications are not supported in this browser."));
      return;
    }
    const perm = Notification.permission;
    const on = notifyWanted();
    const statusText = perm === "denied" ? "Blocked in browser settings" : on ? "Enabled for urgent/high mails while this tab is hidden" : "Off";
    const btn = perm === "denied" ? null
      : on ? h("button", { type: "button", class: "btn small", onclick: () => { setNotifyWanted(false); drawBrowserNote(); toast("Browser notifications turned off"); } }, "Turn off")
      : h("button", { type: "button", class: "btn small", onclick: async () => {
        try {
          const res = perm === "granted" ? "granted" : await Notification.requestPermission();
          if (res === "granted") { setNotifyWanted(true); toast("Browser notifications enabled", "good"); }
          else toast("Notification permission was not granted.", "bad");
        } catch { toast("Could not request notification permission.", "bad"); }
        drawBrowserNote();
      } }, "Enable browser notifications");
    browserBox.replaceChildren(
      h("div", { class: "row spread" },
        h("div", {}, h("strong", {}, "Browser notifications"), h("div", { class: "dim small" }, statusText)),
        btn));
  }
  drawBrowserNote();

  api.get("/settings").then((cfg) => {
    if (!alive) return;
    const qh = cfg.quiet_hours || { on: true, from: "23:00", to: "07:30" };
    const dg = cfg.digest || { on: true, at: "08:30" };
    const qOn = toggle(qh.on, () => {}, "Quiet hours");
    const qFrom = h("input", { type: "time", value: qh.from || "23:00", "aria-label": "Quiet hours start" });
    const qTo = h("input", { type: "time", value: qh.to || "07:30", "aria-label": "Quiet hours end" });
    const dOn = toggle(dg.on, () => {}, "Daily digest");
    const dAt = h("input", { type: "time", value: dg.at || "08:30", "aria-label": "Daily digest time" });
    const defNotify = select(NOTIFY_OPTS, cfg.default_notify || "high", null, "Default notify priority");
    const autoArch = h("input", { type: "number", min: 0, max: 365, value: cfg.auto_archive_low_days ?? 7 });
    const saveBtn = h("button", { type: "submit", class: "btn primary" }, "Save notification settings");

    notifBox.replaceChildren(h("form", { class: "stack", onsubmit: async (e) => {
      e.preventDefault(); saveBtn.disabled = true;
      try {
        await api.patch("/settings", {
          quiet_hours: { on: qOn.checked, from: qFrom.value || "23:00", to: qTo.value || "07:30" },
          digest: { on: dOn.checked, at: dAt.value || "08:30" },
          default_notify: defNotify.value,
          auto_archive_low_days: Math.max(0, parseInt(autoArch.value, 10) || 0),
        });
        toast("Notification settings saved", "good");
      } catch (x) { oops(x); } finally { saveBtn.disabled = false; }
    } },
      h("div", { class: "set-row" },
        h("div", {}, h("strong", {}, "Quiet hours"), h("div", { class: "dim small" }, "Only urgent mail notifies loudly during quiet hours (server timezone).")),
        h("div", { class: "row" }, qOn, qFrom, h("span", { class: "dim small" }, "to"), qTo)),
      h("div", { class: "set-row" },
        h("div", {}, h("strong", {}, "Daily digest"), h("div", { class: "dim small" }, "One daily mail summarising yesterday's unread normal and low mail.")),
        h("div", { class: "row" }, dOn, dAt)),
      h("div", { class: "grid2" },
        field("Default notify threshold", defNotify, "Lowest priority that notifies for new senders."),
        field("Auto-archive low-priority mail (days)", autoArch, "Move read low-priority mail to Archive after N days (0 = never).")),
      h("div", { class: "row" }, saveBtn)));
  }).catch((e) => { if (alive) notifBox.replaceChildren(h("p", { class: "err" }, e.message)); });

  const notifications = panel("notifications", "Notifications", notifBox, h("hr", { class: "sep" }), browserBox);

  // ---- AI access (API keys & client snippets) ----
  const keysBox = h("div", {});
  const snipsHost = h("div", {}, snippetsBox("<key>"));
  async function loadKeys() {
    try {
      const { keys } = await api.get("/keys");
      if (!alive) return;
      keysBox.replaceChildren(keys.length ? h("ul", { class: "rows" }, keys.map((k) => h("li", { class: "key-row" },
        h("div", {},
          h("strong", {}, k.name), " ",
          h("span", { class: "ltag" }, k.scope || "send"),
          h("div", { class: "dim small" },
            h("span", { class: "mono" }, (k.prefix || "smk_") + "…"),
            " · created ", ago(k.created_at),
            " · ", k.last_used_at ? "used " + ago(k.last_used_at) : "never used")),
        h("button", { class: "btn small danger", type: "button", onclick: () => confirmBox("Revoke this key?", `${k.name} stops working immediately.`, "Revoke", async () => { await api.del("/keys/" + k.id); toast("Key revoked", "good"); loadKeys(); }) }, "Revoke"))))
        : h("p", { class: "dim" }, "No API keys yet. Create one with scope “send” for your agents or scripts."));
    } catch (e) { if (alive) keysBox.replaceChildren(h("p", { class: "err" }, e.message)); }
  }
  function newKey() {
    const name = h("input", { type: "text", required: true, placeholder: "Claude Code", maxlength: 60, autofocus: true });
    const scope = select(SCOPE_OPTS, "send", null, "Key scope");
    dialog("New API key", h("div", { class: "stack" },
      field("Name", name, "Used as the default sender name if the agent doesn't pass one."),
      field("Scope", scope, "Default “send” lets agents mail you and read replies to their own questions without reading your whole inbox.")),
      [{ label: "Cancel" }, { label: "Create key", primary: true, run: async () => {
        if (!name.value.trim()) { name.focus(); return false; }
        const r = await api.post("/keys", { name: name.value.trim(), scope: scope.value });
        loadKeys();
        snipsHost.replaceChildren(snippetsBox(r.token));
        dialog("Your new API key", h("div", { class: "stack" },
          h("p", {}, "Copy it now — this token is shown only once."),
          codeBlock(r.token),
          h("h3", {}, "Ready-to-copy setup"),
          snippetsBox(r.token)), [{ label: "Done", primary: true }], "dlg-wide");
      } }]);
  }
  const ai = panel("ai", "AI access",
    h("p", { class: "dim" }, "API keys let agents, scripts and hooks write to your mailbox over MCP or plain HTTP."),
    keysBox,
    h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: newKey }, icon("plus", 14), "New API key")),
    h("h3", {}, "Connect agents & scripts"),
    h("p", { class: "dim small" }, "Replace ", h("span", { class: "mono" }, "<key>"), " with a key created above."),
    snipsHost);
  loadKeys();

  // ---- Mailboxes (agents you can write to) ----
  const boxesBox = h("div", {}, h("p", { class: "dim" }, "Loading…"));
  async function loadBoxes() {
    try {
      const [boxes, { keys }] = await Promise.all([loadMailboxes(), api.get("/keys")]);
      if (!alive) return;
      const readerOpts = [["", "No reader key (only you and full keys)"], ...keys.map((k) => [String(k.id), `${k.name} · ${k.scope}`])];
      boxesBox.replaceChildren(boxes.length ? h("ul", { class: "rows boxes" }, boxes.map((b) => {
        const display = h("input", { type: "text", value: b.display, maxlength: 60, required: true, "aria-label": `Name shown for ${b.name}` });
        const desc = h("input", { type: "text", value: b.description, maxlength: 300, placeholder: "What this agent does", "aria-label": `Description of ${b.name}` });
        const reader = select(readerOpts, b.key_id == null ? "" : String(b.key_id), null, `Reader key of ${b.name}`);
        const save = async () => {
          try {
            await api.put("/mailboxes/" + encodeURIComponent(b.name), { display: display.value.trim() || b.display, description: desc.value.trim(), key_id: reader.value ? Number(reader.value) : null });
            toast(`Saved ${b.name}@agents`, "good"); loadBoxes();
          } catch (e) { oops(e); }
        };
        return h("li", { class: "box-row" },
          h("div", { class: "box-top" },
            h("div", {}, h("a", { href: "#/agent/" + encodeURIComponent(b.name), class: "box-name" }, b.display), " ", h("span", { class: "mono dim small" }, `${b.name}@agents`),
              h("div", { class: "dim small" }, `${b.threads} thread${b.threads === 1 ? "" : "s"}`, " · ", b.last_mail_at ? "last mail " + ago(b.last_mail_at) : "no mail yet",
                b.unread ? ` · ${b.unread} not yet read by the agent` : "")),
            h("button", { class: "btn small danger", type: "button", onclick: () => confirmBox("Delete this mailbox?", `${b.display} can't be written to anymore. Its threads and mails stay.`, "Delete", async () => { await api.del("/mailboxes/" + encodeURIComponent(b.name)); toast("Mailbox deleted", "good"); loadBoxes(); }) }, "Delete")),
          h("div", { class: "grid2" }, field("Name shown", display), field("Reader key", reader, "The key that reads this mailbox.")),
          field("Description", desc),
          h("div", { class: "row" }, h("button", { class: "btn small", type: "button", onclick: save }, "Save")));
      }))
        : h("p", { class: "dim" }, "No mailboxes yet. An agent opens one with the MCP tool ", h("span", { class: "mono" }, "open_mailbox"), ", or make one below."));
    } catch (e) { if (alive) boxesBox.replaceChildren(h("p", { class: "err" }, e.message)); }
  }
  const newName = h("input", { type: "text", required: true, placeholder: "trader", maxlength: 40, pattern: "[a-z0-9][a-z0-9-]*", "aria-label": "New mailbox name" });
  const mailboxes = panel("mailboxes", "Mailboxes",
    h("p", { class: "dim" }, "Agents you can write to. Each mailbox is read by one API key; its agent answers in the same thread."),
    boxesBox,
    h("form", { class: "row-inline slim", onsubmit: async (e) => {
      e.preventDefault();
      const name = newName.value.trim().toLowerCase();
      if (!name) return;
      try { await api.put("/mailboxes/" + encodeURIComponent(name), {}); newName.value = ""; toast(`Made ${name}@agents`, "good"); loadBoxes(); } catch (x) { oops(x); }
    } }, newName, h("button", { class: "btn", type: "submit" }, icon("plus", 14), "New mailbox")),
    h("p", { class: "dim small" }, "An agent with a send key claims a mailbox and reads it with ",
      h("span", { class: "mono" }, "GET /api/v1/mailboxes/<name>/inbox?wait=60"), ", then answers with ", h("span", { class: "mono" }, "reply_to"), "."));
  loadBoxes();

  // ---- Activity log ----
  const actBox = h("div", {}, h("p", { class: "dim" }, "Loading…"));
  const activity = panel("activity", "Activity log", actBox);
  api.get("/activity?limit=50").then(({ activity: list }) => {
    if (!alive) return;
    actBox.replaceChildren(list?.length ? h("ul", { class: "rows act" }, list.map((x) => h("li", {},
      h("time", { class: "mono dim small", datetime: x.at, title: when(x.at) }, ago(x.at)),
      h("span", { class: "act-who" }, h("strong", {}, x.who || "—"), " ", h("span", { class: "kind-tag" }, x.via)),
      h("span", { class: "dim act-sum" }, x.summary || x.action, x.mail_id ? [" ", h("a", { class: "mono small", href: "#/m/" + x.mail_id }, "#" + x.mail_id)] : null))))
      : h("p", { class: "dim" }, "No activity recorded yet."));
  }).catch((e) => { if (alive) actBox.replaceChildren(h("p", { class: "err" }, e.message)); });

  // ---- Trash ----
  const trashBox = h("div", {}, h("p", { class: "dim" }, "Loading…"));
  async function loadTrash() {
    try {
      const { mails } = await api.get("/mails?view=trash&limit=50");
      if (!alive) return;
      trashBox.replaceChildren(mails?.length ? h("ul", { class: "rows" }, mails.map((m) => h("li", { class: "key-row" },
        h("div", { class: "tr-info" },
          h("a", { href: "#/m/" + m.id, class: "tr-subj" }, m.subject || "(no subject)"),
          h("div", { class: "dim small" }, fromName(m), m.trashed_at ? [" · trashed ", ago(m.trashed_at)] : "")),
        h("div", { class: "row" },
          h("button", { class: "btn small", type: "button", onclick: async () => { try { await restoreMail(m.id); toast("Restored", "good"); loadTrash(); } catch (e) { oops(e); } } }, "Restore"),
          h("button", { class: "btn small danger", type: "button", onclick: () => confirmBox("Delete forever?", `“${m.subject || "This mail"}” will be removed for good.`, "Delete forever", async () => { await deleteForever(m.id); refreshCounts(); loadTrash(); }) }, "Delete forever")))))
        : h("p", { class: "dim" }, "Trash is empty. Trashed mail is purged automatically after the retention period."));
    } catch (e) { if (alive) trashBox.replaceChildren(h("p", { class: "err" }, e.message)); }
  }
  const trash = panel("trash", "Trash",
    h("div", { class: "row spread" }, h("span", { class: "dim small" }, "Restore trashed mails or delete them permanently."), h("a", { class: "small dim", href: "#/v/trash" }, "Open Trash view →")),
    trashBox);
  loadTrash();

  body.append(account, notifications, ai, mailboxes, activity, trash);

  const sec = params?.get("section");
  if (sec) {
    requestAnimationFrame(() => document.getElementById("s-" + sec)?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  return () => { alive = false; };
}
