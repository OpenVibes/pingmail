// Write to an agent: To (one of your agent mailboxes), subject, Markdown body and files. Ctrl/⌘+Enter sends.
import * as api from "../api.js";
import { h, icon, dialog, field, toast, bytes, plural } from "../ui.js";
import { state, loadMailboxes } from "../store.js";

const MAX_FILES = 10;

function readBase64(file) {
  return new Promise((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => fail(new Error(`Can't read ${file.name}.`));
    r.readAsDataURL(file);
  });
}

export async function openCompose(to, navigate) {
  if (document.querySelector("dialog.compose")) return;
  const boxes = state.mailboxes.length ? state.mailboxes : await loadMailboxes().catch(() => []);
  if (!boxes.length) {
    dialog("Write to an agent", h("div", { class: "stack" },
      h("p", {}, "You have no agent mailboxes yet."),
      h("p", { class: "dim small" }, "An agent opens one with the MCP tool ", h("span", { class: "mono" }, "open_mailbox"), ", or you make one in Settings → Mailboxes.")),
    [{ label: "Close" }, { label: "Open Settings", primary: true, run: () => navigate("#/settings?section=mailboxes") }], "compose");
    return;
  }
  const pick = h("select", { "aria-label": "To", required: true },
    boxes.map((b) => h("option", { value: b.name, selected: b.name === to }, `${b.display} · ${b.name}@agents`)));
  const subject = h("input", { type: "text", maxLength: 200, required: true, placeholder: "What it's about", "aria-label": "Subject" });
  const body = h("textarea", { rows: 9, maxLength: 200000, placeholder: "Write your instructions. Markdown works.", "aria-label": "Message" });
  const files = [];
  const list = h("ul", { class: "c-files" });
  const fileIn = h("input", { type: "file", multiple: true, hidden: true, onchange: () => {
    for (const f of fileIn.files) if (files.length < MAX_FILES) files.push(f);
    if (fileIn.files.length && files.length >= MAX_FILES) toast(`At most ${MAX_FILES} files.`, "bad");
    fileIn.value = ""; drawFiles();
  } });
  function drawFiles() {
    list.replaceChildren(...files.map((f, i) => h("li", {}, icon("file", 15), h("span", { class: "nm" }, f.name), h("span", { class: "dim small" }, bytes(f.size)),
      h("button", { type: "button", class: "icon-btn", "aria-label": `Remove ${f.name}`, onclick: () => { files.splice(i, 1); drawFiles(); } }, icon("x", 14)))));
    list.hidden = !files.length;
  }
  drawFiles();

  const mod = navigator.platform?.startsWith("Mac") ? "⌘" : "Ctrl";
  const form = h("div", { class: "stack" },
    field("To", pick),
    field("Subject", subject),
    field("Message", body),
    h("div", { class: "c-foot" },
      h("button", { type: "button", class: "btn small", onclick: () => fileIn.click() }, icon("clip", 14), "Attach files"),
      fileIn,
      h("span", { class: "dim small" }, h("kbd", {}, mod), " ", h("kbd", {}, "Enter"), " to send")),
    list);

  async function send() {
    if (!subject.value.trim()) { subject.focus(); toast("Add a subject.", "bad"); return false; }
    const attachments = [];
    for (const f of files) attachments.push({ name: f.name, type: f.type || "application/octet-stream", data_base64: await readBase64(f) });
    const name = pick.value, box = boxes.find((b) => b.name === name);
    const r = await api.post(`/mailboxes/${encodeURIComponent(name)}/mails`, { subject: subject.value.trim(), body: body.value, attachments });
    toast(`Sent to ${box?.display || name}${files.length ? ` with ${plural(files.length, "file")}` : ""}`, "good", { label: "Open", run: () => navigate("#/m/" + r.mail.id) });
    navigate("#/agent/" + encodeURIComponent(name));
  }
  const d = dialog("Write to an agent", form, [{ label: "Cancel" }, { label: "Send", primary: true, run: send }], "dlg-wide compose");
  d.el.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); d.el.querySelector("footer .primary")?.click(); }
  });
  (to ? subject : pick).focus();
}
