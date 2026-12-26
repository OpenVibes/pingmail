"""Settings, all from environment variables (see server/.env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _int(value: str | None, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value))) if value else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    data: Path = Path("/data")              # database and attachments
    port: int = 8770
    bind: str = "0.0.0.0"
    registration: str = "closed"            # "open" lets anyone who can reach the port make an account
    ai: bool = True
    ollama: str = "http://127.0.0.1:11434"
    model: str = "qwen2.5:3b"
    tz: str = "UTC"                         # quiet hours, digest time, and what `today` means
    notify_url: str = ""                    # alerts to Pingdesk; off unless both are set
    notify_key: str = ""
    max_attachment_mb: int = 10
    trash_days: int = 30
    session_days: int = 30
    run_background: bool = True             # watchers scheduler, AI lane, digest; tests switch it off
    demo: bool = False                      # watchers never fetch
    demo_tick: int = 0                      # seconds between made-up mails in demo mode (0 = off)

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            data=Path(e("SMARTMAIL_DATA", "/data")),
            port=_int(e("SMARTMAIL_PORT"), 8770, 1, 65535),
            bind=e("SMARTMAIL_BIND", "0.0.0.0"),
            registration=(e("SMARTMAIL_REGISTRATION") or "closed").lower(),
            ai=(e("SMARTMAIL_AI") or "on").lower() not in ("off", "0", "false", "no"),
            ollama=(e("SMARTMAIL_OLLAMA") or "http://127.0.0.1:11434").rstrip("/"),
            model=e("SMARTMAIL_MODEL") or "qwen2.5:3b",
            tz=e("SMARTMAIL_TZ") or "UTC",
            notify_url=(e("NOTIFY_URL") or "").strip(),
            notify_key=(e("NOTIFY_KEY") or "").strip(),
            max_attachment_mb=_int(e("SMARTMAIL_MAX_ATTACHMENT_MB"), 10, 1, 500),
            trash_days=_int(e("SMARTMAIL_TRASH_DAYS"), 30, 1, 3650),
            session_days=_int(e("SMARTMAIL_SESSION_DAYS"), 30, 1, 365),
            run_background=(e("SMARTMAIL_BACKGROUND", "1") != "0"),
        )
