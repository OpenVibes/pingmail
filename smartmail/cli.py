"""`smartmail` CLI: serve, create-key, reset-password, send and demo."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from urllib.parse import urlencode


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="smartmail", description="Smart Mail server and CLI tools")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)

    k = sub.add_parser("create-key", help="create an API key for an account and print it once")
    k.add_argument("--email", required=True)
    k.add_argument("--name", default="CLI")
    k.add_argument("--scope", choices=("send", "full", "read"), default="send")

    rp = sub.add_parser("reset-password", help="set a new random password for an account and print it")
    rp.add_argument("--email", required=True)

    snd = sub.add_parser("send", help="send a plain-text mail from stdin to a Smart Mail server")
    snd.add_argument("--key", default=os.environ.get("SMARTMAIL_KEY", ""), help="API key (or SMARTMAIL_KEY)")
    snd.add_argument("--subject", required=True)
    snd.add_argument("--priority", default="", choices=("", "auto", "urgent", "high", "normal", "low"))
    snd.add_argument("--sender", default="")
    snd.add_argument("--thread", default="")
    snd.add_argument("--dedupe", default="")
    snd.add_argument("--labels", default="")
    snd.add_argument("--kind", default="", choices=("", "agent", "app", "watcher"))
    snd.add_argument("--server", default=os.environ.get("SMARTMAIL_SERVER", "http://127.0.0.1:8770"))

    d = sub.add_parser("demo", help="run a throwaway demo server with made-up mail and watchers")
    d.add_argument("--port", type=int, default=8771)

    a = p.parse_args(argv)

    from .config import Settings

    if a.cmd == "serve":
        import uvicorn
        from .app import create_app

        st = Settings.from_env()
        uvicorn.run(create_app(st), host=a.host or st.bind, port=a.port or st.port, proxy_headers=False)
        return 0

    if a.cmd == "demo":
        from .demo import run_demo

        return run_demo(a.port)

    if a.cmd == "send":
        import httpx

        if not a.key:
            print("Pass --key smk_... or set SMARTMAIL_KEY.", file=sys.stderr)
            return 2
        body = sys.stdin.read() if not sys.stdin.isatty() else ""
        params = {k_: v_ for k_, v_ in {
            "subject": a.subject,
            "priority": a.priority,
            "sender": a.sender,
            "thread": a.thread,
            "dedupe": a.dedupe,
            "labels": a.labels,
            "kind": a.kind,
        }.items() if v_}
        url = f"{a.server.rstrip('/')}/api/v1/send?{urlencode(params)}"
        try:
            r = httpx.post(
                url,
                content=body.encode("utf-8"),
                headers={"Authorization": f"Bearer {a.key}", "Content-Type": "text/plain; charset=utf-8"},
                timeout=15.0,
            )
        except httpx.HTTPError as e:
            print(f"Could not reach {a.server}: {e}", file=sys.stderr)
            return 1
        if r.status_code >= 400:
            print(r.text, file=sys.stderr)
            return 1
        print(r.text)
        return 0

    from .auth import Auth
    from .db import DB

    st = Settings.from_env()
    st.data.mkdir(parents=True, exist_ok=True)
    auth = Auth(DB(st.data / "smartmail.sqlite"))
    user = auth.find_user(a.email)
    if not user:
        print(f"No account with the email {a.email}.", file=sys.stderr)
        return 2
    if a.cmd == "create-key":
        raw, _ = auth.issue(user["id"], "key", a.name, a.scope)
        print(raw)
        return 0
    if a.cmd == "reset-password":
        new = secrets.token_urlsafe(14)
        auth.set_password(user["id"], new)
        print(f"New password for {user['email']}: {new}\nAll other sessions were signed out. Change it after signing in.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
