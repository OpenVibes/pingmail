# Smart Mail contract (v1)

Smart Mail: a self-hosted inbox that your agents, watchers and apps write to. Anything that needs you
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
`from:{kind:"system",name:"Smart Mail"}`, label `digest`, priority low). If Ollama is down, mails arrive untouched and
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
