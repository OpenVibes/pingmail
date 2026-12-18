// Talks to the server. The session is an HttpOnly cookie, so there is no token to keep here.
// Every request that changes something carries X-SmartMail: 1 (the server's CSRF guard).
export class ApiError extends Error {
  constructor(status, body) {
    const d = body?.detail;
    super(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : status === 0 ? "Can't reach the server." : `The server answered ${status}.`);
    this.status = status;
  }
}

async function call(method, path, body, form) {
  const opt = { method, headers: {}, credentials: "same-origin" };
  if (method !== "GET") opt.headers["X-SmartMail"] = "1";
  if (form) opt.body = form;
  else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch("/api/v1" + path, opt); } catch { throw new ApiError(0, null); }
  const json = await r.json().catch(() => null);
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("signed-out"));
    throw new ApiError(r.status, json);
  }
  return json;
}

export const get = (p) => call("GET", p);
export const post = (p, b = {}) => call("POST", p, b);
export const patch = (p, b) => call("PATCH", p, b);
export const put = (p, b = {}) => call("PUT", p, b);
export const del = (p) => call("DELETE", p);
export const qs = (o) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries(o)) if (v !== undefined && v !== null && v !== "") p.set(k, v); const s = p.toString(); return s ? "?" + s : ""; };
export const attachmentUrl = (id) => `/api/v1/attachments/${encodeURIComponent(id)}`;
