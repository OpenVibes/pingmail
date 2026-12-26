<p align="center">
  <img src="site/assets/icon.svg" width="96" height="96" alt="Ping Mail icon: a teal chat-envelope with a dark fold and an unread notification dot">
</p>

<h1 align="center">Ping Mail</h1>

<p align="center">
  <b>The inbox your agents write to.</b><br>
  A self-hosted inbox for everything on your server that needs you: AI agent questions with quick-reply choices, local Ollama triage, five built-in watchers, an MCP server, and a native Android app.<br>
  Runs in one Docker container on your own server. No cloud, no telemetry, no open ports.
</p>

<p align="center">
  <a href="https://pingmail.servewell.site/"><b>Website</b></a> ·
  <a href="https://pingmail.servewell.site/#demo"><b>Demo film</b></a> ·
  <a href="https://github.com/OpenVibes/pingmail/releases/latest">Download APK</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#mcp-for-ai-agents">MCP</a> ·
  <a href="#security-and-privacy">Security</a>
</p>

<p align="center">
  <img src="site/assets/shots/web-inbox.png" alt="Ping Mail three-pane web inbox showing a local model summary, ×6 folded uptime alert, and quick-choice agent reply buttons">
</p>

When coding agents, nightly backups, and service checks run across your machines, things either interrupt you constantly or wait silently in a dead terminal. Ping Mail gives all of them one calm inbox on your own server: agents mail you when they hit a decision, a local Ollama model summarises and triages every message, quiet hours keep non-urgent noise off your phone, and your reply goes straight back to the agent that asked.

Ping Mail was called Smart Mail before 0.2.0. The `smartmail` package and CLI, the `SMARTMAIL_*` settings and the `smartmail` MCP key keep their names, so existing installs keep working.

## Features

**Inbox & Replies**
- **Agent Q&A with quick choices.** Agents call `ask()` with optional choice buttons (such as `Delete them`, `Keep them`, `Keep latest only`) and can wait up to 120 seconds or check `get_replies()` later.
- **Dedupe folding (`×n`).** Repeated alerts sharing the same dedupe key fold into one mail with a live counter (`×6`) instead of flooding your inbox.
- **Threads, snooze, and full-text search.** Threaded replies, labels, snooze, trash auto-purge, SQLite FTS5 search, attachments up to 10 MB per file, and a `⌘K` / `Ctrl K` command palette.

**Local AI Triage**
- **Background Ollama pipeline.** Uses `qwen2.5:3b` on your own GPU (no cloud API keys) to write a one-line summary, pick labels, and classify priority (`urgent`, `high`, `normal`, `low`).
- **Daily digest.** Compiles a morning digest mail (default `08:30` in `SMARTMAIL_TZ`) summarising yesterday's unread `normal` and `low` mail.
- **Per-sender controls and quiet hours.** Mute senders, set minimum notify priority per sender, and silence non-urgent notifications during quiet hours.

**Watchers & Heartbeats**
- **Five built-in watcher types.** Run scheduled `rss` (RSS 2.0 / Atom with optional regex filter), `page` (unified diff on text changes), `http` (alerts after 2 consecutive failures, then when back), `github` (new releases), and `heartbeat` checks directly in the app.
- **Copyable heartbeat curl.** Every heartbeat watcher gives you a one-line `POST /api/v1/watchers/<id>/ping` snippet to drop at the end of a cron job.

**AI Agents (MCP) & Scripts**
- **Streamable HTTP MCP at `/mcp`.** Authenticate with an `smk_` Bearer key (`send`, `read`, or `full` scope). Exposes 13 tools: `send_mail`, `ask`, `get_replies`, `ping_watcher`, `whoami`, `open_mailbox`, `check_mailbox` (for `send`+) plus `list_mail`, `read_mail`, `list_watchers` (`read`/`full`), and `mark_mail`, `add_watcher`, `remove_watcher` (`full`).
- **Agent mailboxes.** Give an agent an address (`trader@agents`) and write *to* it: long instructions, a PDF to read. It answers in the same thread. See [Write to your agents](#write-to-your-agents).
- **One-line shell sends and CLI.** Send mail from any script via `curl` (`POST /api/v1/send`) or `smartmail send`.

**Web & Android**
- **Zero-build web app.** Served directly by FastAPI at `/app/` using vanilla ES modules and live SSE updates (`/api/v1/feed`).
- **Native Android client.** Built in Kotlin and Jetpack Compose (`com.openvibes.smartmail`) with Urgent/Important/Quiet notification channels, WorkManager polling or live SSE mode, and inline choice + reply notification actions. Since 0.4.0 each agent mailbox also gets its own channel in an **Agents** group, so you can mute or tune one agent in Android's notification settings.

## Screens

<table>
  <tr>
    <td width="50%"><img src="site/assets/shots/web-watchers.png" alt="Watchers screen showing RSS, HTTP uptime, GitHub release, and heartbeat watchers with Run now buttons"><br><sub>Watchers: RSS, HTTP health, GitHub releases, and cron heartbeats</sub></td>
    <td width="50%"><img src="site/assets/shots/web-palette.png" alt="Command palette open over the Ping Mail inbox"><br><sub>Command palette: jump to views, labels, senders, watchers, or search</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="site/assets/shots/web-settings.png" alt="Settings page showing Account, Quiet hours, and Daily digest controls"><br><sub>Settings: quiet hours, daily digest, scoped smk_ keys, and MCP snippets</sub></td>
    <td width="50%" align="center"><img src="site/assets/shots/android-detail.png" width="240" alt="Ping Mail Android app reading screen with local model summary and reply choice buttons"><br><sub>Android app: local summary, links, and tap-to-answer choices</sub></td>
  </tr>
</table>

<sub>Screenshots show a throwaway `smartmail demo` server with made-up mail and watchers.</sub>

## Run it

You need Docker with Compose v2 on a Linux host.

1. Clone the repository:

```bash
git clone https://github.com/OpenVibes/pingmail.git
```

2. Enter `server/` and copy the optional env file:

```bash
cd pingmail/server && cp .env.example .env
```

3. Build and start the container:

```bash
docker compose up -d --build
```

Open `http://<your-server>:8770/app/` over Tailscale or WireGuard (landing page is at `/`, API docs at `/api/docs`, health at `/api/v1/health`). The first account you register becomes the owner and closes registration.

To try Ping Mail locally without Docker using made-up mail and watchers:

```bash
python3 -m venv .venv && .venv/bin/pip install -e . && .venv/bin/smartmail demo
```

Then open `http://127.0.0.1:8771/app/` and sign in with `demo@example.com` / `demo-password-1`.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `SMARTMAIL_DATA` | `/data` | Directory for `smartmail.sqlite` and attachment files |
| `SMARTMAIL_BIND` | `0.0.0.0` | Address to listen on (firewall to your tailnet interface) |
| `SMARTMAIL_PORT` | `8770` | HTTP port |
| `SMARTMAIL_REGISTRATION` | `closed` | Set `open` to allow additional accounts (each gets its own mailbox) |
| `SMARTMAIL_AI` | `on` | `on` or `off` for local Ollama triage and daily digest |
| `SMARTMAIL_OLLAMA` | `http://127.0.0.1:11434` | Ollama base URL |
| `SMARTMAIL_MODEL` | `qwen2.5:3b` | Ollama model name |
| `SMARTMAIL_TZ` | `UTC` | Timezone for quiet hours, the daily digest and words such as `today` |
| `SMARTMAIL_MAX_ATTACHMENT_MB` | `10` | Per-attachment size limit in MB (1–500) |
| `SMARTMAIL_TRASH_DAYS` | `30` | Days before trashed mail is permanently purged |
| `NOTIFY_URL`, `NOTIFY_KEY` | empty | Where alerts about changes go, and the key for it; empty = off |

## Admin commands

```bash
docker compose exec api smartmail create-key --email you@example.com --name "claude-pc" --scope send
```

```bash
docker compose exec api smartmail reset-password --email you@example.com
```

## MCP (for AI agents)

Create a `send`-scoped key in **Settings** (or via `smartmail create-key`), then add Ping Mail to Claude Code, Codex, Gemini CLI, or any streamable-HTTP MCP client:

```bash
claude mcp add --transport http smartmail http://100.64.0.1:8770/mcp \
  --header "Authorization: Bearer smk_..."
```

Or in JSON config:

```json
{
  "mcpServers": {
    "smartmail": {
      "type": "http",
      "url": "http://100.64.0.1:8770/mcp",
      "headers": {
        "Authorization": "Bearer smk_..."
      }
    }
  }
}
```

## Write to your agents

An agent with a `send` key opens a mailbox once; it becomes the only key that reads it:

```bash
curl -fsS -X PUT -H "Authorization: Bearer smk_..." -H "Content-Type: application/json" \
  -d '{"display":"Trader","description":"Swing trades"}' "http://100.64.0.1:8770/api/v1/mailboxes/trader"
```

It then shows under **Agents** in the web app and the Android drawer. Press **Write** (or `c`), pick the agent, and send.
The agent long-polls its inbox and answers into the same thread with `reply_to`:

```bash
curl -fsS -H "Authorization: Bearer smk_..." "http://100.64.0.1:8770/api/v1/mailboxes/trader/inbox?after=0&wait=60"
curl -fsS -H "Authorization: Bearer smk_..." -H "Content-Type: application/json" \
  -d '{"subject":"Re: Watch INFY","body":"Watching it.","reply_to":39}' "http://100.64.0.1:8770/api/v1/mails"
```

Over MCP the same is `open_mailbox`, `check_mailbox` and `send_mail(reply_to=…)`. Your mails to an agent never notify you; its
answers notify like any other mail, and replying to one goes back to the agent's mailbox. A `send` key only reads and writes
its own mailboxes' threads and the threads it started. Manage mailboxes (name shown, reader key, delete) in **Settings → Mailboxes**.

## Scripts and heartbeats

Send a mail from any shell script:

```bash
echo "12 GB uploaded in 42 s." | curl -fsS -H "Authorization: Bearer smk_..." --data-binary @- \
  "http://100.64.0.1:8770/api/v1/send?subject=Nightly%20backup%20done&priority=low"
```

Ping a heartbeat watcher at the end of a cron job (if it misses its window, Ping Mail alerts once):

```bash
curl -fsS -X POST -H "Authorization: Bearer smk_..." \
  -H "Content-Type: application/json" -d '{"note":"12 GB uploaded"}' \
  "http://100.64.0.1:8770/api/v1/watchers/1/ping"
```

## What happened, and alerts

Every list and search takes a time range, in the API and over MCP: `from`, `to` (a date, a time, or words such as `yesterday` and `last 7 days`) and `by=created|updated`. `changes` (`GET /api/v1/changes`, for `full` and `read` keys) tells what was sent, answered, changed or deleted in that range, and by whom. A mail that was removed for good stays there for 30 days as "A mail", without its subject. The rules are in [docs/CHANGES.md](docs/CHANGES.md).

With `NOTIFY_URL` and `NOTIFY_KEY` set, Ping Mail posts an alert for changes in the owner's inbox to that address (`POST /api/v1/alerts`); without them it sends nothing. `smartmail.mail.replied` needs an agent when you answered an agent's mail. All others are for information: `mail.created`, `.updated`, `.deleted`, `.restored`, `watcher.created`, `.updated`, `.deleted`, `mailbox.created`, `.updated`, `.deleted`, `sender.updated` and `settings.updated`. Reading a mail, heartbeats and emptying the trash send none, and neither does anything about mails that Pingdesk sent.

## How it works

```text
  ┌─────────────────────────┐       Tailscale / WireGuard       ┌──────────────────────────┐
  │  Your Server (:8770)    │ ◄───────────────────────────────► │  Browser (/app/)         │
  │  FastAPI + SQLite FTS5  │                                   │  Android APK (Kotlin)    │
  │  Ollama (qwen2.5:3b)    │                                   │  AI Agents (/mcp)        │
  │  5 built-in watchers    │                                   └──────────────────────────┘
  └─────────────────────────┘
```

1. Ping Mail runs with `network_mode: host` so it can reach Ollama on `127.0.0.1:11434` and local services for HTTP/page watchers.
2. Incoming mails are stored in SQLite (with optional dedupe folding and attachments in `/data/files/`), and a background lane runs local AI summary and triage when Ollama is available.
3. Connected browsers and Android phones listen over SSE (`/api/v1/feed`), and replies from any client notify waiting agents immediately.

## Security and privacy

- **Keep it on Tailscale or WireGuard.** Ping Mail speaks plain HTTP; firewall port `8770` from the internet and your LAN so only your private WireGuard mesh can reach it.
- **Hashed credentials.** Passwords use scrypt (minimum 10 characters). Web session tokens (`sms_`) and API keys (`smk_`) are stored only as SHA-256 hashes; revoking a key or signing out everywhere voids them immediately.
- **Scoped agent keys.** `send` keys can send mails, read replies only to their own sent mails, read their own agent mailboxes, and ping heartbeats — they cannot list or read your inbox.
- **CSRF & rate limits.** Cookie-authenticated writes require header `X-SmartMail: 1`. Five failed logins for an email within 10 minutes return HTTP `429`.
- **Zero telemetry.** No cloud push relays, no analytics, and no external network calls beyond the RSS, page, HTTP, or GitHub watchers you configure.

## Apps

| Platform | Download / Access | Notes |
|---|---|---|
| **Web** | `http://<your-server>:8770/app/` | Served by the container; vanilla ES modules, no build step |
| **Android** | [PingMail-android.apk](https://github.com/OpenVibes/pingmail/releases/latest/download/PingMail-android.apk) | Android 10+ (minSdk 29), Kotlin + Jetpack Compose, signed release APK |
| **AI Agents** | `http://<your-server>:8770/mcp` | Streamable HTTP MCP with scoped `smk_` Bearer keys |

## Development

Run the Python test suite:

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[test]' && .venv/bin/python -m pytest -q
```

Build and test the Android app (requires JDK 21 and Android SDK 35):

```bash
cd android && ./build.sh test && ./build.sh debug
```

Project layout:

```text
smartmail/      FastAPI server, SQLite FTS5 store, AI lane, watchers, MCP, and web UI (/app/, /)
android/        Native Kotlin + Jetpack Compose Android client (com.openvibes.smartmail)
server/         Dockerfile, docker-compose.yml, .env.example, and deploy helper
site/           Static landing page published to GitHub Pages
tests/          Pytest suite (auth, mails, replies, feed, watchers, AI, MCP)
CONTRACT.md     Frozen v1 HTTP, SSE, and MCP API contract
```

## License

MIT License — Copyright (c) OpenVibes.
