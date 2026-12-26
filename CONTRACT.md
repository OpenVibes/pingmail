# Ping Mail contract (v1, + agent mailboxes in 0.3.0)

Ping Mail: a self-hosted inbox that your agents, watchers and apps write to. Anything that needs you
(an agent waiting on a question, a job that finished, a watcher that found news, a service that went
down) lands here as a mail, gets triaged by a local model, and reaches your phone by priority.
You can reply, and the agent that asked reads your answer.
Slogan: "The inbox your agents write to."

This file is the contract between the server (`smartmail/*.py`), the web app (`smartmail/web/`) and the
Android app (`android/`). Field names here are frozen: later changes only add optional fields.

## Basics

- Server: Python 3 + FastAPI, package `smartmail`, CLI `smartmail`. Docker Compose project `smartmail`,
  `network_mode: host` (it reaches the host's Ollama on 127.0.0.1:11434), volume `data:/data`.
- Env (generic defaults; personal values only in the server's `.env`):
  `SMARTMAIL_DATA` (/data), `SMARTMAIL_BIND` (0.0.0.0), `SMARTMAIL_PORT` (8770),
  `SMARTMAIL_REGISTRATION` (closed|open, default closed),
  `SMARTMAIL_AI` (on|off, default on), `SMARTMAIL_OLLAMA` (http://127.0.0.1:11434), `SMARTMAIL_MODEL` (qwen2.5:3b),
  `SMARTMAIL_TZ` (default UTC; used for quiet hours and the digest time),
  `SMARTMAIL_MAX_ATTACHMENT_MB` (10), `SMARTMAIL_TRASH_DAYS` (30).
- Paths: `/` landing page (`smartmail/web/landing/`), `/app/` web app (`smartmail/web/app/`, `index.html` + ES modules),
  `/api/docs`, `/api/v1/...`, `/mcp`.
- `GET /api/v1/health` → `{"app":"smartmail","version":"0.1.0","ok":true,"ai":"ready"|"off"|"unreachable"}` (no auth).
- Errors: HTTP status + `{"detail": "<human sentence>"}`.
- Times are ISO 8601 UTC strings (`2026-12-13T10:00:00Z`). Ids of mails, threads, attachments, watchers and keys are integers.

## Auth

- Accounts: email + password (scrypt, min 10 chars). The first account is the owner (`role:"owner"`); after that
  registration is closed unless `SMARTMAIL_REGISTRATION=open` (new accounts get `role:"member"`). Each account has its
  own mailbox; agents write to the mailbox of the account that owns their API key.
- Web sessions `sms_…` (30 days, sliding), API keys `smk_…` (full or send-only or read-only). Only hashes are stored.
  - `full`: everything the owner of the key can do.
  - `send`: may send mails, ask, read replies to mails *it sent*, ping watchers. Cannot read the rest of the inbox. The default for agents.
  - `read`: GET routes only.
- Login and register set an HttpOnly, `SameSite=Strict`, `Path=/` cookie `sms` with the session token and also return it
  in JSON (the Android app uses the bearer token). The server accepts the cookie or `Authorization: Bearer <sms_|smk_>`.
- Requests authenticated by cookie that change anything (POST/PATCH/PUT/DELETE) must send header `X-SmartMail: 1` (CSRF guard); otherwise 403.
- 5 failed logins per email per 10 minutes → 429.

| Method | Path | Body | Answer |
|---|---|---|---|
| GET | /api/v1/auth/state | – | `{"needs_owner":bool,"registration_open":bool}` (no auth) |
| POST | /api/v1/auth/register | `{email,password,name}` | `{token,user}` |
| POST | /api/v1/auth/login | `{email,password,device?}` | `{token,user}` (`device` names the session, e.g. "Android · S23") |
| POST | /api/v1/auth/logout | – | `{ok:true}` |
| POST | /api/v1/auth/logout-all | – | `{ok:true}` (voids every session and key of the user) |
| GET | /api/v1/auth/me | – | `{user}` |
| PATCH | /api/v1/auth/me | `{name?}` | `{user}` |
| POST | /api/v1/auth/password | `{current,new}` | `{ok:true}` (voids other sessions) |
| GET | /api/v1/keys | – | `{keys:[{id,name,scope,created_at,last_used_at,prefix}]}` |
| POST | /api/v1/keys | `{name,scope:"full"|"send"|"read"}` | `{key:{…},token:"smk_…"}` (token shown once) |
| DELETE | /api/v1/keys/{id} | – | `{ok:true}` |

`user` = `{id,email,name,role,created_at}`.

## Mails

```json
{
  "id": 412,
  "thread_id": 77,
  "from": {"kind":"agent","name":"Claude · surflex","key_id":3,"key_name":"claude-pc"},
      // kind: "agent" | "watcher" | "app" | "system" | "user" (your own replies)
      // name: what the sender called itself (`sender` field when sending), else the key's name
  "subject": "Need your OK to delete 3 old builds",
  "body": "Markdown text …",
  "preview": "first ~160 chars of the body as plain text",
  "priority": "high",            // "urgent" | "high" | "normal" | "low"
  "priority_source": "sender",   // "sender" | "ai" (sender sent "auto") | "rule" (changed by a sender rule) | "user"
  "needs_reply": true,           // the sender is waiting for an answer
  "choices": ["Delete them", "Keep them"],   // optional quick answers (max 6, ≤ 40 chars each)
  "replied": false,              // true once you replied (or picked a choice)
  "labels": ["builds"],
  "links": [{"label":"Open the log","url":"http://100.64.0.1:8780/app/"}],
  "attachments": [{"id":9,"name":"log.txt","type":"text/plain","size":2048}],
  "source": {"app":"idlebeat","ref":"session-1234"},   // optional, free text, for the sender's own bookkeeping
  "count": 1,                    // > 1 when later sends with the same dedupe key were folded into this mail
  "ai": {"summary":"Wants to delete 3 old APK builds to free 2 GB.","labels":["builds"],"priority":"normal"},
      // null until the model ran (or when AI is off / the body is short); "priority" = what the model suggested
  "created_at": "...", "updated_at": "...",
  "read_at": null, "starred": false, "archived": false,
  "snoozed_until": null,          // while in the future the mail is hidden from Inbox and shown in Snoozed
  "trashed_at": null
}
```

- **Threads.** A sender may pass `thread` (any string ≤ 120 chars, e.g. `"surflex-deploy"`). Mails with the same thread
  string from the same account share `thread_id`; without it every mail starts its own thread. Your replies live in
  the thread as mails with `from.kind:"user"`.
- **Dedupe.** A sender may pass `dedupe` (≤ 120 chars). If an unarchived, untrashed mail with the same dedupe key exists
  from the last 24 h, that mail is updated instead (subject/body/priority replaced, `count` + 1, `updated_at` now,
  `read_at` cleared) and no new mail is made. Watchers use this so "Surflex is down" doesn't arrive 40 times.
- **Priority** `auto` (or missing) when sending → `normal` until the model suggests one (then `priority_source:"ai"`).
  The model may only move `auto` mails, never a priority the sender chose.
- **Views** (the `view` query parameter):
  - `inbox`: not archived, not trashed, not snoozed into the future, not from `user`.
  - `needs`: inbox mails with `needs_reply && !replied`, plus unread `urgent` ones. ("Needs you")
  - `starred`, `snoozed`, `archive` (archived, not trashed), `trash`, `sent` (your replies), `all` (not trashed).

| Method | Path | Body | Answer |
|---|---|---|---|
| GET | /api/v1/mails | `?view=inbox&q=&label=&sender=&priority=&unread=0|1&limit=50&before=<id>` | `{mails:[mail],counts:{inbox,unread,needs,starred,snoozed}}` newest first (by `updated_at`, then id); `q` is full-text (SQLite FTS5 over subject, body, sender name, labels) |
| POST | /api/v1/mails | `{subject, body?, priority?, sender?, kind?("agent"|"app"|"watcher"), labels?, links?, thread?, dedupe?, needs_reply?, choices?, source?, attachments?:[{name,type,data_base64}]}` | `{mail}` (201; `{mail, deduped:true}` with 200 when folded) |
| GET | /api/v1/mails/{id} | – | `{mail, thread:[mail …oldest first]}` (does not mark read) |
| PATCH | /api/v1/mails/{id} | `{read?, starred?, archived?, snoozed_until?, priority?, labels?}` | `{mail}` (`read:true` sets `read_at`) |
| POST | /api/v1/mails/bulk | `{ids:[…], action:"read"|"unread"|"archive"|"unarchive"|"star"|"unstar"|"trash"}` | `{ok:true,changed:n}` |
| DELETE | /api/v1/mails/{id} | – | `{ok:true}`: moves to trash (purged after `SMARTMAIL_TRASH_DAYS`) |
| POST | /api/v1/mails/{id}/restore | – | `{mail}` |
| DELETE | /api/v1/mails/{id}?forever=1 | – | `{ok:true}` (only from trash) |
| POST | /api/v1/mails/{id}/reply | `{text?, choice?}` (one is required) | `{reply:mail}`: stored in the thread, sets `replied:true` and `read_at` on the mail |
| GET | /api/v1/mails/{id}/replies | `?wait=0..120&after=<reply id>` | `{replies:[mail]}` your replies to that mail, oldest first. With `wait`, holds the request until a reply newer than `after` arrives or the time runs out (long poll). A `send` key may only read replies to mails it sent. |
| GET | /api/v1/attachments/{id} | – | the file (`Content-Disposition: attachment`, real type only for png/jpeg/webp/gif/pdf/plain text, else `application/octet-stream`) |
| POST | /api/v1/mails/{id}/attachments | multipart `file` | `{mail}` (for files too big for base64 in JSON) |
| GET | /api/v1/labels | – | `{labels:[{name,count,unread}]}` |
| GET | /api/v1/senders | – | `{senders:[sender]}` |
| PATCH | /api/v1/senders/{id} | `{muted?, notify?, emoji?}` | `{sender}` |
| GET | /api/v1/activity | `?limit=50` | `{activity:[{id,at,who,via,action,mail_id,summary}]}` (`via` = "web" / "api" / "mcp" / "watcher" / "system") |
| GET | /api/v1/stream | – | Server-Sent Events, see below |
| GET | /api/v1/feed | `?since=<seq>` | notification feed for phones, see below |

**Plain send** for shell scripts, cron jobs and hooks (bearer key, no JSON):
`POST /api/v1/send?subject=…&priority=…&sender=…&thread=…&dedupe=…&labels=a,b&kind=…` with the body as plain text
(`text/plain`) or `application/x-www-form-urlencoded` field `body`. Answer `{id, deduped}`.
Example: `echo "Backup finished, 12 GB" | curl -s -H "Authorization: Bearer smk_…" --data-binary @- "http://<server>:8770/api/v1/send?subject=Backup%20done&priority=low"`.

Limits: subject ≤ 200 chars, body ≤ 200 KB, ≤ 10 attachments, each ≤ `SMARTMAIL_MAX_ATTACHMENT_MB`.
Links must be http(s). Body Markdown is rendered by the clients; the web app must sanitise it (no raw HTML, no
`javascript:` links, images only from the same origin or `data:`).

### Senders and notifications

A *sender* is created the first time a name sends (per account): `{id, name, kind, emoji, muted, notify, last_at, count}`.
- `muted:true`: new mails from it go straight to Archive, never notify.
- `notify`: the lowest priority that notifies: `"urgent"|"high"|"normal"|"low"|"never"`, default `"high"`.

Account notification settings (in `GET/PATCH /api/v1/settings`):
```json
{"quiet_hours": {"on": true, "from": "23:00", "to": "07:30"},   // in SMARTMAIL_TZ; only urgent notifies loudly then
 "digest": {"on": true, "at": "08:30"},                         // daily digest mail of yesterday's unread normal/low mail
 "default_notify": "high",
 "auto_archive_low_days": 7}                                    // read low-priority mail moves to Archive after N days (0 = never)
```

Each mail gets `notify` at creation: `"loud"` (urgent always, high outside quiet hours), `"quiet"` (would notify but in
quiet hours, or normal when the sender's `notify` allows normal), `"none"`. It is part of the stream and feed events, not
of the mail object.

### Live updates

`GET /api/v1/stream`: `text/event-stream`, cookie or bearer auth, a `: ping` comment every 20 s.
- `event: mail` / `data: {"mail":{…},"notify":"loud"|"quiet"|"none","new":true|false}` on a new or deduped mail.
- `event: changed` / `data: {"ids":[…]}` when mails were read, archived, starred, replied, trashed (client refetches them or the list).
- `event: counts` / `data: {counts}` whenever the counts change.

`GET /api/v1/feed?since=<seq>`: what changed since the phone last looked.
`{seq, events:[{seq, at, type:"mail"|"changed", mail?, notify?, ids?}]}`. Keeps the last 500 events (in the DB, so it
survives restarts). `since=0` or missing → `{seq, events:[]}` (just the cursor). Used by the Android app's
WorkManager poll and its foreground "Live" service.

## Watchers

A *watcher* runs on the server on a schedule and mails you what it finds. Each new item is one mail with
`from:{kind:"watcher", name:<watcher name>}`, the watcher's priority and labels, and a dedupe key so repeats fold.

```json
{
  "id": 5, "name": "Hacker News: self-hosted", "kind": "rss",
  "config": {"url":"https://example.com/feed.xml", "match":"self-hosted|homelab"},
  "interval_s": 1800,           // 60..86400
  "priority": "low", "labels": ["news"], "enabled": true,
  "last_run_at": "...", "last_ok": true, "last_error": "", "next_run_at": "...", "found": 12,
  "created_at": "..."
}
```

Kinds and their `config`:
- `rss`: `{url, match?}`: RSS 2.0 or Atom; mails each entry not seen before (remembered by guid/link). `match` is an
  optional case-insensitive regex on title + summary. The first run only records what's there (no flood).
- `page`: `{url, selector_text?}`: fetches a page, strips it to text (optionally only the part after the first line
  containing `selector_text`), and mails a short unified diff when the text changed.
- `http`: `{url, expect:"200-399"}`: mails "X is down" (dedupe per watcher) after 2 failures in a row, and "X is back" when it recovers.
- `github`: `{repo:"owner/name"}`: new releases from `https://api.github.com/repos/<repo>/releases` (unauthenticated).
- `heartbeat`: `{every_s, grace_s?}`: something outside pings `POST /api/v1/watchers/{id}/ping` (or MCP `ping_watcher`);
  if no ping arrives for `every_s + grace_s` it mails "X went quiet" once, and "X is back" on the next ping.
  A ping may carry `{"note":"…"}` which is kept as `last_error`/`last_note`.

Fetching uses httpx with a "SmartMail/0.1" user agent, 15 s timeout, 2 MB response cap. One watcher never blocks another.

| Method | Path | Body | Answer |
|---|---|---|---|
| GET | /api/v1/watchers | – | `{watchers:[watcher]}` |
| POST | /api/v1/watchers | watcher fields (name, kind, config required) | `{watcher}` |
| PATCH | /api/v1/watchers/{id} | any fields | `{watcher}` |
| DELETE | /api/v1/watchers/{id} | – | `{ok:true}` |
| POST | /api/v1/watchers/{id}/run | – | `{watcher, mails:n}` (runs now) |
| POST | /api/v1/watchers/{id}/ping | `{note?}` | `{ok:true}` (`send` keys allowed) |

## Local AI (Ollama)

When `SMARTMAIL_AI=on` and Ollama answers, a single background lane (one call at a time, `keep_alive:"1m"`, 60 s timeout)
processes each new mail whose body is over 280 characters or whose priority is `auto`: it returns JSON
`{summary (one sentence ≤ 140 chars), labels (≤ 3 lowercase words), priority}`, stored in `mail.ai`. Labels from the model
are added to the mail's labels only if that label already exists in the mailbox (no label sprawl). The daily digest is
written by the same model from the subjects + summaries of yesterday's unread normal/low mail (one mail,
`from:{kind:"system",name:"Ping Mail"}`, label `digest`, priority low). If Ollama is down, mails arrive untouched and
the digest falls back to a plain list. Never block a send on the model.

## MCP (`/mcp`, streamable HTTP, Bearer API key, `mcp<2`)

Tools (a `send` key gets only the first five):
- `send_mail(subject, body="", priority="auto", labels=[], links=[], thread="", dedupe="", sender="", attachments=[])` → `{id, deduped}`.
  Tool description tells agents: use it for things the user should know later (a job finished, a result, news);
  `urgent` only when something is broken or blocked right now.
- `ask(question, details="", choices=[], priority="high", thread="", sender="", wait_seconds=0)` → `{id, reply|null}`:
  sends a `needs_reply` mail; with `wait_seconds` (≤ 120) waits for the answer. The description tells agents to call
  `get_replies` later instead of waiting longer.
- `get_replies(mail_id, wait_seconds=0)` → `{replies:[{id,text,choice,at}]}`.
- `ping_watcher(watcher_id, note="")` → `{ok}`.
- `whoami()` → `{account, key_name, scope, server}`.
- (full/read keys) `list_mail(view="inbox", q="", limit=20)`, `read_mail(id)`, `list_watchers()`.
- (full keys) `mark_mail(id, read?, archived?, starred?)`, `add_watcher(name, kind, config, interval_s=1800, priority="low", labels=[])`,
  `remove_watcher(id)`.

Every change is logged in activity with `via:"mcp"` and the key's name as `who`.
Settings → AI access shows, for a new key, ready commands:
`claude mcp add --transport http smartmail <origin>/mcp --header "Authorization: Bearer <key>"` and the same for Codex
(`config.toml`) and Gemini, plus the `curl` plain-send line.

## CLI

`smartmail serve`, `smartmail create-key --email … --name … [--scope send|full|read]`, `smartmail reset-password --email …`,
`smartmail send --key … --subject … [--priority …] [--server …]` (posts to a server; reads body from stdin),
`smartmail demo [--port 8771]`: a throwaway server on 127.0.0.1 with a temp data folder, account `demo@example.com` /
`demo-password-1`, AI off, and made-up mail: about 30 mails from senders like "Claude · notes-app", "Codex · video-job",
"Nightly backup", "Release watcher", "Uptime" across all priorities, two threads with replies, three that need a reply
(one with choices), a deduped mail with `count` 6, attachments (a small PNG and a text log), labels, one snoozed,
a few archived and one in trash; plus four watchers (rss, http, github, heartbeat; none actually fetch in demo mode).
`SMARTMAIL_DEMO_TICK=<s>` (default 45, 0 = off) adds a new made-up mail every N seconds so live updates can be seen.
Used for every screenshot and layout check.

## Agent mailboxes (0.3.0, additive)

A **mailbox** is a named address an agent reads, so you can write *to* an agent (long instructions, a PDF to read)
and get its answer back in the same thread. Shown as `<name>@agents` (display only; there is no SMTP).

```json
{"id":3, "name":"trader", "display":"Trader", "description":"Swing trades on NSE",
 "key_id":7, "key_name":"pingbuddy",          // the key that reads it (null = only full keys/sessions can)
 "created_at":"…", "last_mail_at":"…"|null,
 "unread":2,                                  // your mails + replies in its threads the reader hasn't fetched yet
 "threads":5}
```

- `name`: `[a-z0-9][a-z0-9-]{0,39}`, unique per account.
- **Who makes one:** a session, a `full` key or a `send` key. A `send` key that creates (or `PUT`s) a mailbox
  becomes its reader (`key_id`); it may not take over a mailbox another key reads (409). Sessions/full keys may set
  `key_id` to any of the account's keys, or null.
- **A thread belongs to a mailbox** when it was started by writing to the mailbox, or when its first mail was sent
  with `mailbox`. Threads get an optional `mailbox` field (name or null) in every mail answer (`mail.mailbox`).
- New optional mail fields: `mailbox` (string|null), `to_mailbox` (string|null, set on mails *you* wrote to a mailbox),
  `reply_to` (mail id|null).

| Method | Path | Body | Answer |
|---|---|---|---|
| GET | /api/v1/mailboxes | – | `{mailboxes:[mailbox]}` (a `send` key sees only the ones it reads) |
| PUT | /api/v1/mailboxes/{name} | `{display?, description?, key_id?}` | `{mailbox}` (201 when new) |
| DELETE | /api/v1/mailboxes/{name} | – | `{ok:true}` (session/full only; threads and mails stay, `mailbox` kept as plain text) |
| POST | /api/v1/mailboxes/{name}/mails | `{subject, body?, thread_id?, attachments?:[{name,type,data_base64}]}` | `{mail}` (201): a mail from you (`from.kind:"user"`, `to_mailbox:name`). Without `thread_id` it starts a new thread of that mailbox; with one, the thread must belong to the mailbox. Session/full only. Never notifies. |
| GET | /api/v1/mailboxes/{name}/inbox | `?after=<mail id>&wait=0..120` | `{mails:[mail]}` oldest first: every mail from you in this mailbox's threads with id > `after` (written to the mailbox, or a reply in one of its threads). With `wait`, long-polls like `/replies`. Reader key or session/full. Fetching sets the mailbox's read cursor (`unread` drops). |

- **Agents answer** with `POST /api/v1/mails` (or `send_mail`) and the new optional fields:
  - `reply_to: <id>`: puts the mail in that mail's thread (must be a thread the key may write to: one of its
    mailboxes' threads, or a thread it started). Sets `replied:true` on the mail it answers if that mail was yours.
  - `mailbox: "<name>"`: the key must read that mailbox; a new thread (or the `thread` string's thread) then belongs to it.
- Your normal `POST /mails/{id}/reply` in a mailbox thread also shows up in that mailbox's inbox (so replying to an
  agent's report continues the conversation).
- Views: `view=mailbox&mailbox=<name>` lists the threads of one mailbox (newest first, one row per thread = its
  latest mail, plus `thread_count`). `sent` also contains mails you wrote to mailboxes. `counts` gains
  `mailboxes:{<name>:unread_for_you}` where unread_for_you = unread agent mails in that mailbox's threads.
- Stream/feed: agent mails in a mailbox thread are normal `mail` events (they notify by the usual rules). Your own
  mails to a mailbox emit `changed` only.
- Activity: `mailbox.create|update|delete`, `mail.to_mailbox`.

MCP additions (also for `send` keys):
- `open_mailbox(name, display="", description="")` → `{mailbox}` (claims it for this key).
- `check_mailbox(name, after=0, wait_seconds=0)` → `{mails:[{id,thread_id,subject,body,attachments,at}]}` (wait ≤ 120).
- `send_mail` and `ask` gain `mailbox=""` and `reply_to=0`.

Clients:
- **Web:** sidebar section **Agents** (one row per mailbox with its unread count, hidden when there are none); a
  mailbox view (its threads); a **Write** button (top bar and in a mailbox view) opening a compose panel: To (mailbox
  picker), subject, Markdown body, attachments; Ctrl/⌘+Enter sends. In a mailbox thread the reply box writes back
  to the agent. Settings → **Mailboxes**: list, rename display/description, choose the reader key, delete.
- **Android:** drawer section **Agents** with unread counts, a mailbox screen (threads), a compose screen (To,
  subject, body, attach a file), reply in mailbox threads. Hooks: `--es test_open mailbox:<name>|compose|compose:<name>`.

Settled by the 0.3.0 build (where the text above left it open):
- Every mail answer carries `mailbox`, `to_mailbox` and `reply_to` (null when unset); `choice` stays on your replies only.
  `thread_count` appears only in `view=mailbox` rows. The MCP tool count for `send` keys is now seven.
- `PUT` by a session or full key without `key_id` leaves the reader as it is (a new mailbox has none). `display` defaults
  to the name in title case (`server-fixer` → "Server Fixer"); `display` ≤ 60 chars, `description` ≤ 300. A revoked
  key stops being a reader (`key_id` becomes null). `open_mailbox` with a full key also makes that key the reader.
  Deleting a mailbox keeps the name on its threads; a mailbox made later with the same name gets them back.
- Status codes: bad name 400; unknown mailbox, `reply_to` mail or `thread_id` 404; a send key that doesn't read the
  mailbox, or `reply_to` into a thread it may not write, 403; `thread_id` of another mailbox, `reply_to` together with
  a different `mailbox`, or a `thread` string that belongs to another mailbox 409.
- `mailbox` with a `thread` string that already exists: the thread joins the mailbox if it has none and was started by
  the same key (or the caller is a session/full key), else 403. A send key posting by `thread` string into another
  key's mailbox thread is refused (403); sends into threads without a mailbox behave exactly as before.
- `POST /mailboxes/{name}/mails` with `thread_id` may leave `subject` empty: it becomes "Re: <the thread's first subject>".
- `/inbox` returns at most 100 mails per call (page with `after`); read keys may use it only when they are the reader.
  Mailbox `unread` counts your mails above the read cursor; `counts.mailboxes` lists every mailbox (0 included) and
  counts unread, untrashed agent mails. `view=mailbox` includes archived mails, never trashed ones.
- A `send` key may download attachments (`GET /attachments/{id}`) of mails it sent and of its mailboxes' threads.

## Times and changes (0.3.1, additive)

[docs/CHANGES.md](docs/CHANGES.md) has the rules all our apps share. In Ping Mail:

- `/mails`, `/senders`, `/watchers`, `/mailboxes` take `from`, `to`, `by`; `/activity` takes `from` and `to`; MCP `list_mail` and
  `list_watchers` take all three. A mail's `updated_at` moves when it comes again with new text, as before, not when it is read or moved.
- New fields: `updated_at` on watchers and mailboxes, `created_at` and `updated_at` on senders, `deleted_at` (the same as `trashed_at`) on
  mails in the trash.
- `GET /changes` and MCP `changes` for sessions, `full` and `read` keys. Kinds: `smartmail.mail.created|updated|replied|deleted|restored|purged`,
  `.watcher.created|updated|deleted|pinged`, `.mailbox.created|updated|deleted`, `.sender.updated`, `.settings.updated`. A line about several
  mails has their ids in `mails`. The text of an answer isn't in it: `read_mail` has it.
- `purged` stays 30 days. Every line about a mail that is gone says "A mail" and nothing of its content. `GET /activity` is as it was.
- The log keeps 2,000 lines per account, and everything from the last 30 days.
- Alerts are only about the owner's account. No alert for a mail with `source.app` = `pingdesk` or a `dedupe` starting with `pingdesk:`,
  nor for any mail in its thread, so the two can't answer each other in circles.

## Agent channels (Android 0.4.0; no server change)

Notifications keep working the way they do today (the same way as Idlebeat): a WorkManager check of the feed every
15 minutes, plus the optional **Live** foreground service that holds the stream open for instant alerts. No outside push
service is used.

- An **Agents** notification channel group: mails in a mailbox thread from its agent (any sender in that thread except
  you and the system) notify on that agent's own channel, named by the mailbox's display name ("Garden Helper"),
  created as mailboxes appear and never deleted automatically (so Android keeps your settings for it). Each agent can
  then be muted or made silent in Android's settings. A quiet mail on an agent channel is posted silently.
- Everything else keeps the Urgent / Important / Quiet channels. Agent `needs_reply` mails keep their choice buttons
  and inline Reply.
- Settings → Notifications gains a row **Agents** that opens Android's channel settings for the group.
- Debug hooks: `--es test_open notifications`, `--es test_feed 1` (runs the feed check once).
