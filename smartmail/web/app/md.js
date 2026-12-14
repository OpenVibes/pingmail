// A small, safe Markdown renderer. It builds DOM nodes directly (never innerHTML), so any HTML in the text
// shows up as text. Supported: headings, paragraphs, line breaks, lists (nested by indent), task boxes,
// blockquotes, fenced and indented code, rules, tables, **bold**, *italic*, ~~strike~~, `code`, links, autolinks,
// images from the same origin or data:image only. Links open in a new tab with rel=noopener noreferrer.
import { h } from "./ui.js";

export function safeUrl(url) {
  const u = String(url || "").trim();
  if (/^(https?:|mailto:)/i.test(u)) return u;
  if (/^#\//.test(u)) return u;                       // an in-app route
  if (/^\/(?!\/)/.test(u)) return u;                  // same origin
  return null;
}
const safeImg = (src) => {
  const s = String(src || "").trim();
  if (/^data:image\/(png|jpe?g|gif|webp);base64,[a-z0-9+/=\s]+$/i.test(s)) return s;
  if (/^\/(?!\/)/.test(s)) return s;
  return null;
};
function a(href, kids) {
  const ext = !href.startsWith("#/");
  return h("a", { href, target: ext ? "_blank" : null, rel: ext ? "noopener noreferrer" : null }, kids);
}

// ---- inline ----
const RULES = [
  ["code", /`([^`\n]+)`/],
  ["img", /!\[([^\]\n]*)\]\(\s*([^)\s]+)(?:\s+"[^"\n]*")?\s*\)/],
  ["link", /\[([^\]\n]+)\]\(\s*([^)\s]+)(?:\s+"[^"\n]*")?\s*\)/],
  ["auto", /<?\b(https?:\/\/[^\s<>()]+(?:\([^\s<>()]*\)[^\s<>()]*)*[^\s<>().,;:!?'"\]])>?/],
  ["strong", /\*\*(?=\S)([\s\S]*?\S)\*\*|__(?=\S)([\s\S]*?\S)__(?!\w)/],
  ["del", /~~(?=\S)([\s\S]*?\S)~~/],
  ["em", /\*(?=[^\s*])([^*\n]*?[^\s*])\*|(?<![\w\\])_(?=\S)([^_\n]*?\S)_(?!\w)/],
  ["br", / {2,}\n|\\\n/],
  ["esc", /\\([\\`*_{}[\]()#+\-.!~|>])/],
];
export function inline(text) {
  const out = document.createDocumentFragment();
  let rest = String(text);
  while (rest) {
    let best = null;
    for (const [kind, re] of RULES) {
      const m = re.exec(rest);
      if (m && (!best || m.index < best.m.index)) best = { kind, m };
    }
    if (!best) { out.append(rest); break; }
    const { kind, m } = best;
    if (m.index) out.append(rest.slice(0, m.index));
    rest = rest.slice(m.index + m[0].length);
    if (kind === "code") out.append(h("code", {}, m[1]));
    else if (kind === "img") {
      const src = safeImg(m[2]);
      out.append(src ? h("img", { src, alt: m[1], loading: "lazy", class: "md-img" }) : `[image: ${m[1] || m[2]}]`);
    } else if (kind === "link") {
      const url = safeUrl(m[2]);
      out.append(url ? a(url, inline(m[1])) : inline(m[1]));
    } else if (kind === "auto") out.append(a(m[1], m[1]));
    else if (kind === "strong") out.append(h("strong", {}, inline(m[1] ?? m[2])));
    else if (kind === "del") out.append(h("del", {}, inline(m[1])));
    else if (kind === "em") out.append(h("em", {}, inline(m[1] ?? m[2])));
    else if (kind === "br") out.append(h("br"));
    else if (kind === "esc") out.append(m[1]);
  }
  return out;
}

// ---- blocks ----
const RE = {
  fence: /^ {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/,
  heading: /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/,
  hr: /^ {0,3}([-*_])(\s*\1){2,}\s*$/,
  quote: /^ {0,3}> ?(.*)$/,
  li: /^( *)([-*+]|\d{1,9}[.)])\s+(.*)$/,
  indented: /^( {4}|\t)(.*)$/,
  tableSep: /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/,
};
const cells = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));

function blocks(lines, depth = 0) {
  const out = document.createDocumentFragment();
  if (depth > 8) { out.append(h("p", {}, lines.join("\n"))); return out; }
  let i = 0;
  const blank = (l) => !l || !l.trim();
  while (i < lines.length) {
    const line = lines[i];
    if (blank(line)) { i++; continue; }
    let m;
    if ((m = RE.fence.exec(line))) {
      const close = m[1][0], len = m[1].length, body = [];
      i++;
      while (i < lines.length && !new RegExp(`^ {0,3}\\${close}{${len},}\\s*$`).test(lines[i])) body.push(lines[i++]);
      i++;
      out.append(h("pre", { class: "md-code", "data-lang": m[2] || null }, h("code", {}, body.join("\n"))));
      continue;
    }
    if ((m = RE.heading.exec(line))) { out.append(h("h" + Math.min(6, m[1].length + 1), { class: "md-h" }, inline(m[2]))); i++; continue; }
    if (RE.hr.test(line)) { out.append(h("hr")); i++; continue; }
    if (RE.quote.test(line)) {
      const body = [];
      while (i < lines.length && !blank(lines[i]) && (m = RE.quote.exec(lines[i]) || [null, lines[i]])) { body.push(m[1]); i++; }
      out.append(h("blockquote", {}, blocks(body, depth + 1)));
      continue;
    }
    if ((m = RE.li.exec(line))) {
      const ordered = /\d/.test(m[2]), base = m[1].length, list = h(ordered ? "ol" : "ul");
      if (ordered && parseInt(m[2], 10) !== 1) list.start = parseInt(m[2], 10);
      while (i < lines.length) {
        const im = RE.li.exec(lines[i]);
        if (!im || im[1].length !== base || /\d/.test(im[2]) !== ordered) break;
        const item = [im[3]], pad = base + im[2].length + 1;
        i++;
        while (i < lines.length) {
          const l = lines[i];
          if (blank(l)) { if (i + 1 < lines.length && /^\s+/.test(lines[i + 1]) && lines[i + 1].search(/\S/) > base) { item.push(""); i++; continue; } break; }
          const ind = l.search(/\S/);
          if (ind > base) { item.push(l.slice(Math.min(ind, pad))); i++; continue; }
          if (RE.li.test(l) || RE.heading.test(l) || RE.fence.test(l) || RE.quote.test(l)) break;
          item.push(l.trim()); i++;   // lazy continuation
        }
        const li = h("li");
        const task = /^\[([ xX])\]\s+/.exec(item[0]);
        if (task) { item[0] = item[0].slice(task[0].length); li.classList.add("task"); li.append(h("input", { type: "checkbox", checked: task[1] !== " ", disabled: true, "aria-label": task[1] !== " " ? "done" : "not done" })); }
        const sub = item.findIndex((l, k) => k > 0 && (RE.li.test(l) || RE.fence.test(l) || blank(l)));
        if (sub < 0) li.append(inline(item.join("\n")));
        else { li.append(inline(item.slice(0, sub).join("\n"))); li.append(blocks(item.slice(sub), depth + 1)); }
        list.append(li);
      }
      out.append(list);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && RE.tableSep.test(lines[i + 1])) {
      const head = cells(line), align = cells(lines[i + 1]).map((c) => c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : null);
      i += 2;
      const rows = [];
      while (i < lines.length && !blank(lines[i]) && lines[i].includes("|")) rows.push(cells(lines[i++]));
      const td = (tag, c, k) => { const e = h(tag, {}, inline(c)); if (align[k]) e.style.textAlign = align[k]; return e; };
      out.append(h("div", { class: "md-table" }, h("table", {},
        h("thead", {}, h("tr", {}, head.map((c, k) => td("th", c, k)))),
        h("tbody", {}, rows.map((r) => h("tr", {}, head.map((_, k) => td("td", r[k] ?? "", k))))))));
      continue;
    }
    if (RE.indented.test(line)) {
      const body = [];
      while (i < lines.length && (RE.indented.test(lines[i]) || (blank(lines[i]) && RE.indented.test(lines[i + 1] || "")))) body.push(lines[i++].replace(/^( {4}|\t)/, ""));
      out.append(h("pre", { class: "md-code" }, h("code", {}, body.join("\n"))));
      continue;
    }
    const para = [];
    while (i < lines.length && !blank(lines[i]) && !RE.fence.test(lines[i]) && !RE.heading.test(lines[i]) && !RE.quote.test(lines[i]) && !RE.hr.test(lines[i]) && !(para.length && RE.li.test(lines[i]))) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    out.append(h("p", {}, inline(para.join("\n"))));
  }
  return out;
}

export function renderMarkdown(text) {
  const box = h("div", { class: "md" });
  box.append(blocks(String(text || "").replace(/\r\n?/g, "\n").split("\n")));
  return box;
}
