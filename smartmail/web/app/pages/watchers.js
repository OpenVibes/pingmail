// Watchers screen (#/watchers): scheduled server checks (RSS, page diff, HTTP uptime, GitHub releases, heartbeat).
import * as api from "../api.js";
import { h, icon, field, toggle, select, dialog, confirmBox, copy, toast, oops, ago, when, plural } from "../ui.js";
import { PRIORITIES, priorityEl } from "../parts.js";

const KINDS = [
  ["rss", "RSS / Atom feed"],
  ["page", "Web page diff"],
  ["http", "HTTP uptime"],
  ["github", "GitHub releases"],
  ["heartbeat", "Heartbeat ping"],
];

function fmtDur(s) {
  if (!s && s !== 0) return "";
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  const hrs = s / 3600;
  return Number.isInteger(hrs) ? `${hrs} h` : `${hrs.toFixed(1)} h`;
}

function configSummary(w) {
  const c = w.config || {};
  if (w.kind === "rss") return c.url + (c.match ? ` · match /${c.match}/i` : "");
  if (w.kind === "page") return c.url + (c.selector_text ? ` · after “${c.selector_text}”` : "");
  if (w.kind === "http") return `${c.url || ""} · expect ${c.expect || "200-399"}`;
  if (w.kind === "github") return c.repo || "";
  if (w.kind === "heartbeat") return `expected every ${fmtDur(c.every_s)}` + (c.grace_s ? ` (+${fmtDur(c.grace_s)} grace)` : "");
  return "";
}

function pingUrl(id) { return `${location.origin}/api/v1/watchers/${id}/ping`; }
function pingCurl(id) { return `curl -s -X POST -H "Authorization: Bearer <key>" -H "Content-Type: application/json" -d '{"note":"ok"}' "${pingUrl(id)}"`; }

function codeLine(text, label = "Copy") {
  return h("div", { class: "code" },
    h("code", { class: "mono" }, text),
    h("button", { type: "button", class: "btn small", onclick: () => copy(text, "Copied") }, icon("copy", 14), label));
}

function watcherDialog(existing, onSaved) {
  const isEdit = !!existing;
  const nameIn = h("input", { type: "text", required: true, maxlength: 100, placeholder: "e.g. Release watcher", value: existing?.name || "", autofocus: true });
  const kindSel = select(KINDS, existing?.kind || "rss", () => renderConfig(), "Watcher kind");
  if (isEdit) kindSel.disabled = true;
  const intervalIn = h("input", { type: "number", min: 60, max: 86400, step: 60, value: existing?.interval_s ?? 1800 });
  const prioSel = select(PRIORITIES, existing?.priority || "low", null, "Priority");
  const labelsIn = h("input", { type: "text", placeholder: "news, ops", value: (existing?.labels || []).join(", ") });
  const enabledIn = h("input", { type: "checkbox", checked: existing ? !!existing.enabled : true });

  const cfgBox = h("div", { class: "stack" });
  const intervalWrap = field("Check interval (seconds)", intervalIn, "Between 60 s (1 min) and 86400 s (24 h).");
  let readConfig = () => ({});

  function renderConfig() {
    const k = kindSel.value;
    const c = existing && existing.kind === k ? (existing.config || {}) : {};
    intervalWrap.hidden = k === "heartbeat";
    cfgBox.replaceChildren();

    if (k === "rss") {
      const url = h("input", { type: "url", required: true, placeholder: "https://example.com/feed.xml", value: c.url || "" });
      const match = h("input", { type: "text", placeholder: "self-hosted|homelab", value: c.match || "" });
      cfgBox.append(
        field("Feed URL", url, "RSS 2.0 or Atom feed. The first run records existing items without flooding your inbox."),
        field("Filter regex (optional)", match, "Case-insensitive regex matched against each item's title and summary."),
      );
      readConfig = () => {
        if (!url.value.trim()) { url.focus(); throw new Error("Enter a feed URL."); }
        const out = { url: url.value.trim() };
        if (match.value.trim()) out.match = match.value.trim();
        return out;
      };
    } else if (k === "page") {
      const url = h("input", { type: "url", required: true, placeholder: "https://example.com/changelog", value: c.url || "" });
      const sel = h("input", { type: "text", placeholder: "Latest changes", value: c.selector_text || "" });
      cfgBox.append(
        field("Page URL", url, "Fetches the page as plain text and mails a short unified diff whenever it changes."),
        field("Start after text (optional)", sel, "Only compare the text after the first line containing this phrase."),
      );
      readConfig = () => {
        if (!url.value.trim()) { url.focus(); throw new Error("Enter a page URL."); }
        const out = { url: url.value.trim() };
        if (sel.value.trim()) out.selector_text = sel.value.trim();
        return out;
      };
    } else if (k === "http") {
      const url = h("input", { type: "url", required: true, placeholder: "https://example.com/health", value: c.url || "" });
      const expect = h("input", { type: "text", placeholder: "200-399", value: c.expect || "200-399" });
      cfgBox.append(
        field("URL to check", url, "Mails “is down” after 2 failures in a row, and “is back” when it recovers."),
        field("Expected HTTP status", expect, "Single code or range, e.g. 200 or 200-399."),
      );
      readConfig = () => {
        if (!url.value.trim()) { url.focus(); throw new Error("Enter a URL to check."); }
        return { url: url.value.trim(), expect: expect.value.trim() || "200-399" };
      };
    } else if (k === "github") {
      const repo = h("input", { type: "text", required: true, placeholder: "owner/name", value: c.repo || "" });
      cfgBox.append(
        field("Repository", repo, "GitHub repository in owner/name format. Mails whenever a new release is published."),
      );
      readConfig = () => {
        const v = repo.value.trim().replace(/^https?:\/\/github\.com\//i, "").replace(/\/+$/, "");
        if (!/^[^/\s]+\/[^/\s]+$/.test(v)) { repo.focus(); throw new Error("Enter a repository as owner/name."); }
        return { repo: v };
      };
    } else if (k === "heartbeat") {
      const every = h("input", { type: "number", required: true, min: 60, value: c.every_s ?? 3600 });
      const grace = h("input", { type: "number", min: 0, value: c.grace_s ?? 300 });
      cfgBox.append(
        field("Expected every (seconds)", every, "How often your job or script pings this watcher (e.g. 3600 = 1 h, 86400 = 24 h)."),
        field("Grace period (seconds)", grace, "Extra wait before mailing “went quiet”. Mails “is back” on the next ping."),
        isEdit ? h("div", { class: "stack" },
          h("div", { class: "small dim" }, "Ping URL:"),
          codeLine(pingUrl(existing.id)),
          h("div", { class: "small dim" }, "Example curl (replace <key> with a send or full API key):"),
          codeLine(pingCurl(existing.id))) : h("p", { class: "small dim" }, "After creating the watcher, its ping URL and curl command will appear on its card."),
      );
      readConfig = () => {
        const ev = parseInt(every.value, 10);
        const gr = parseInt(grace.value || "0", 10);
        if (!ev || ev < 60) { every.focus(); throw new Error("Expected interval must be at least 60 seconds."); }
        return { every_s: ev, grace_s: Math.max(0, isNaN(gr) ? 0 : gr) };
      };
    }
  }
  renderConfig();

  const body = h("div", { class: "stack" },
    field("Name", nameIn, "Shown as the sender name on mails from this watcher."),
    field("Kind", kindSel, isEdit ? "Watcher kind can't be changed after creation." : "Choose what this watcher monitors."),
    cfgBox,
    h("div", { class: "grid2" },
      intervalWrap,
      field("Priority", prioSel, "Priority assigned to mails from this watcher.")),
    field("Labels", labelsIn, "Optional comma-separated labels, e.g. news, alerts."),
    h("label", { class: "check" }, enabledIn, "Enabled"),
  );

  dialog(isEdit ? `Edit ${existing.name}` : "New watcher", body, [
    { label: "Cancel" },
    { label: isEdit ? "Save" : "Create watcher", primary: true, run: async () => {
      if (!nameIn.value.trim()) { nameIn.focus(); toast("Enter a watcher name.", "bad"); return false; }
      let config;
      try { config = readConfig(); } catch (e) { toast(e.message, "bad"); return false; }
      const interval_s = Math.max(60, Math.min(86400, parseInt(intervalIn.value, 10) || 1800));
      const labels = labelsIn.value.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
      const payload = { name: nameIn.value.trim(), kind: kindSel.value, config, interval_s, priority: prioSel.value, labels, enabled: enabledIn.checked };
      if (isEdit) {
        await api.patch(`/watchers/${existing.id}`, payload);
        toast("Watcher updated", "good");
      } else {
        await api.post("/watchers", payload);
        toast("Watcher created", "good");
      }
      onSaved();
    } },
  ], "dlg-wide");
}

export async function watchersPage(main) {
  let alive = true;
  const list = h("div", { class: "stack" }, h("p", { class: "dim" }, "Loading…"));
  const page = h("div", { class: "page narrow" },
    h("div", { class: "head" },
      h("div", {}, h("h1", {}, "Watchers"), h("p", { class: "dim" }, "Scheduled checks that run on the server and mail your inbox when something changes.")),
      h("button", { type: "button", class: "btn primary", onclick: () => watcherDialog(null, load) }, icon("plus", 15), "Add watcher")),
    list);
  main.replaceChildren(page);

  async function load() {
    let watchers;
    try { watchers = (await api.get("/watchers")).watchers || []; } catch (e) {
      if (!alive) return;
      list.replaceChildren(h("div", { class: "panel" }, h("p", { class: "err" }, e.message), h("div", { class: "row" }, h("button", { class: "btn small", onclick: load }, "Try again"))));
      return;
    }
    if (!alive) return;
    if (!watchers.length) {
      list.replaceChildren(h("div", { class: "empty" },
        h("h2", {}, "No watchers yet"),
        h("p", {}, "Add an RSS feed, web page diff, HTTP uptime check, GitHub release tracker, or heartbeat monitor."),
        h("button", { type: "button", class: "btn primary", onclick: () => watcherDialog(null, load) }, icon("plus", 15), "Add watcher")));
      return;
    }
    list.replaceChildren(...watchers.map((w) => watcherCard(w)));
  }

  function watcherCard(w) {
    const runBtn = h("button", { type: "button", class: "btn small", onclick: async () => {
      runBtn.disabled = true;
      try {
        const r = await api.post(`/watchers/${w.id}/run`);
        toast(r.mails ? `${w.name}: ${plural(r.mails, "new mail")}` : `${w.name}: checked, nothing new`, "good");
        load();
      } catch (e) { oops(e); runBtn.disabled = false; }
    } }, icon("play", 13), "Run now");

    const sw = toggle(w.enabled, async (checked, inp) => {
      inp.disabled = true;
      try { await api.patch(`/watchers/${w.id}`, { enabled: checked }); load(); } catch (e) { inp.checked = !checked; oops(e); } finally { inp.disabled = false; }
    }, `Enable ${w.name}`);

    const status = !w.last_run_at
      ? h("span", { class: "st-inline dim" }, h("span", { class: "dot" }), "Not run yet")
      : w.last_ok
        ? h("span", { class: "st-inline ok" }, h("span", { class: "dot" }), "OK", h("span", { class: "dim" }, "· ", ago(w.last_run_at)))
        : h("span", { class: "st-inline bad" }, h("span", { class: "dot" }), "Error", h("span", { class: "dim" }, "· ", ago(w.last_run_at)));

    return h("section", { class: "panel w-card" + (w.enabled ? "" : " is-off") },
      h("div", { class: "w-top" },
        h("div", { class: "w-title" },
          h("strong", {}, w.name),
          h("span", { class: "kind-tag" }, w.kind),
          priorityEl(w.priority),
          ...(w.labels || []).map((l) => h("span", { class: "ltag" }, l))),
        h("div", { class: "row" },
          runBtn,
          h("button", { type: "button", class: "icon-btn", title: "Edit", "aria-label": `Edit ${w.name}`, onclick: () => watcherDialog(w, load) }, icon("edit", 15)),
          h("button", { type: "button", class: "icon-btn bad", title: "Delete", "aria-label": `Delete ${w.name}`, onclick: () => confirmBox("Delete watcher?", `${w.name} stops running. Past mails stay in your inbox.`, "Delete", async () => { await api.del(`/watchers/${w.id}`); toast("Watcher deleted", "good"); load(); }) }, icon("bin", 15)),
          sw)),
      h("div", { class: "mono dim small w-cfg" }, configSummary(w)),
      h("div", { class: "w-meta small" },
        status,
        h("span", { class: "dim" }, w.kind === "heartbeat" ? `every ${fmtDur(w.config?.every_s)}` : `every ${fmtDur(w.interval_s)}`),
        h("span", { class: "dim" }, `${w.found || 0} found`),
        w.next_run_at && w.enabled ? h("span", { class: "dim", title: when(w.next_run_at) }, `next ${ago(w.next_run_at)}`) : null),
      w.last_error ? h("p", { class: "small " + (w.last_ok ? "dim" : "err") }, w.last_ok ? `Last note: ${w.last_error}` : w.last_error) : null,
      w.kind === "heartbeat" ? h("div", { class: "w-hb stack" },
        h("div", { class: "small dim" }, "Ping URL (POST with Bearer key):"),
        codeLine(pingUrl(w.id), "Copy URL"),
        codeLine(pingCurl(w.id), "Copy curl")) : null);
  }

  load();
  return () => { alive = false; };
}
