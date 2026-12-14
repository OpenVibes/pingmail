import * as api from "../api.js";
import { field, h } from "../ui.js";

function card(title, text, fields, label, submit, ...after) {
  const err = h("p", { class: "err", role: "alert" });
  const btn = h("button", { class: "btn primary wide", type: "submit" }, label);
  return h("div", { class: "gate" }, h("form", { class: "gate-card", onsubmit: async (e) => {
    e.preventDefault(); err.textContent = ""; btn.disabled = true;
    try { await submit(Object.fromEntries(new FormData(e.target))); } catch (x) { err.textContent = x.message; } finally { btn.disabled = false; }
  } },
    h("div", { class: "gate-brand" }, h("img", { src: "icon.svg", alt: "", width: 28, height: 28 }), h("span", {}, "Smart Mail")),
    h("h1", {}, title),
    h("p", { class: "dim" }, text),
    ...fields, err, btn, ...after));
}

const email = () => field("Email", h("input", { name: "email", type: "email", required: true, autocomplete: "username", autofocus: true, placeholder: "you@example.com" }));
const pass = (ac) => field("Password", h("input", { name: "password", type: "password", required: true, minlength: ac === "new-password" ? 10 : 1, autocomplete: ac }), ac === "new-password" ? "At least 10 characters." : null);
const name = () => field("Name", h("input", { name: "name", required: true, autocomplete: "name", placeholder: "Your name" }));

// authState = {needs_owner, registration_open}; done(user) runs after signing in.
export function gate(authState, done) {
  const enter = async (r) => done(r.user);
  const join = (first) => card(
    first ? "Create the owner account" : "Create an account",
    first ? "This is the first run. Create the owner account for your Smart Mail server." : "Create your own mailbox on this Smart Mail server.",
    [name(), email(), pass("new-password")],
    first ? "Create the owner account" : "Create account",
    async (v) => enter(await api.post("/auth/register", { name: v.name.trim(), email: v.email.trim(), password: v.password })),
    first ? null : h("button", { class: "link", type: "button", onclick: (e) => e.target.closest(".gate").replaceWith(signIn()) }, "I already have an account"),
  );
  const signIn = () => card(
    "Sign in",
    "The inbox your agents write to.",
    [email(), pass("current-password")],
    "Sign in",
    async (v) => enter(await api.post("/auth/login", { email: v.email.trim(), password: v.password, device: "Web browser" })),
    authState.registration_open ? h("button", { class: "link", type: "button", onclick: (e) => e.target.closest(".gate").replaceWith(join(false)) }, "Create an account") : null,
  );
  return authState.needs_owner ? join(true) : signIn();
}
