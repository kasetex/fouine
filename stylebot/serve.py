"""Run every configured bot under one supervisor, plus a status page.

Each bots/<name>.env with a BSKY_HANDLE and BSKY_APP_PASSWORD runs as its own
`python -m stylebot --bot <name> run` process (separate env, separate state).
Crashed bots are restarted with backoff. A small read-only HTTP server shows
each bot's status:

  /         human-readable page
  /status   JSON
  /healthz  200 if every configured bot is running, else 503
"""

from __future__ import annotations

import html
import json
import logging
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv import dotenv_values

log = logging.getLogger(__name__)
BOTS_DIR = Path("bots")
DATA_DIR = Path("data")


def discover_bots() -> dict[str, dict]:
    bots = {}
    for path in sorted(BOTS_DIR.glob("*.env")):
        if path.stem == "example":
            continue
        cfg = dotenv_values(path)
        bots[path.stem] = {
            "source": cfg.get("SOURCE_HANDLE") or "",
            "handle": cfg.get("BSKY_HANDLE") or "",
            "configured": bool(cfg.get("BSKY_HANDLE") and cfg.get("BSKY_APP_PASSWORD")),
        }
    return bots


class Supervisor:
    def __init__(self, bots: dict[str, dict]):
        self.bots = bots
        self.procs: dict[str, subprocess.Popen] = {}
        self.restarts: dict[str, int] = {name: 0 for name in bots}
        self.next_start: dict[str, float] = {name: 0.0 for name in bots}

    def tick(self) -> None:
        for name, info in self.bots.items():
            if not info["configured"]:
                continue
            proc = self.procs.get(name)
            if proc and proc.poll() is None:
                continue
            if proc:  # it died
                self.restarts[name] += 1
                delay = min(600, 15 * 2 ** min(self.restarts[name], 5))
                log.warning("Bot %s exited (%s); restarting in %ds", name, proc.returncode, delay)
                self.next_start[name] = time.time() + delay
                self.procs.pop(name)
            if time.time() >= self.next_start[name]:
                log.info("Starting bot %s", name)
                self.procs[name] = subprocess.Popen(
                    [sys.executable, "-m", "stylebot", "--bot", name, "run"])

    def status(self) -> dict:
        out = {}
        for name, info in self.bots.items():
            proc = self.procs.get(name)
            s = {
                "source": info["source"],
                "bot_handle": info["handle"],
                "state": ("not configured" if not info["configured"]
                          else "running" if proc and proc.poll() is None else "restarting"),
                "restarts": self.restarts[name],
            }
            status_file = DATA_DIR / f"status-{name}.json"
            if status_file.exists():
                try:
                    s.update(json.loads(status_file.read_text()))
                except json.JSONDecodeError:
                    pass
            out[name] = s
        return out

    def healthy(self) -> bool:
        return all(v["state"] == "running" for v in self.status().values()
                   if v["state"] != "not configured")

    def stop(self) -> None:
        for p in self.procs.values():
            p.terminate()


def _ago(ts) -> str:
    if not ts:
        return "never"
    s = int(time.time() - ts)
    if s < 0:
        return f"in {-s // 3600}h {(-s % 3600) // 60}m"
    return f"{s // 3600}h {(s % 3600) // 60}m ago" if s >= 3600 else f"{s // 60}m ago"


def _page(status: dict) -> str:
    rows = []
    for name, s in status.items():
        e = html.escape
        rows.append(f"""
<section>
  <h2>{e(name)} <span class="state {e(s['state'].replace(' ', '-'))}">{e(s['state'])}</span></h2>
  <dl>
    <dt>imitates</dt><dd>@{e(s['source'])}</dd>
    <dt>posts as</dt><dd>@{e(s['bot_handle'] or '—')}</dd>
    <dt>last post</dt><dd>{_ago(s.get('last_post_at'))}{' — ' + e(s['last_post_text']) if s.get('last_post_text') else ''}</dd>
    <dt>next post</dt><dd>{_ago(s.get('next_post_at')) if s.get('next_post_at') else '—'}</dd>
    <dt>replies (last hour)</dt><dd>{s.get('replies_last_hour', 0)}</dd>
    {f"<dt>diary</dt><dd>{s.get('diary_entries', 0)} entries{' — ' + e(s['diary_error']) if s.get('diary_error') else ''}</dd>" if 'diary_entries' in s or s.get('diary_error') else ''}
    <dt>last error</dt><dd>{e(s.get('last_error') or 'none')}</dd>
  </dl>
</section>""")
    return f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60">
<title>stylebot</title>
<style>
 body{{font:15px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#222;background:#fafaf7}}
 h1{{font-size:1.3rem}} h2{{font-size:1.05rem;margin:0 0 .5rem}}
 section{{background:#fff;border:1px solid #e4e4dc;border-radius:8px;padding:1rem 1.2rem;margin:1rem 0}}
 dl{{display:grid;grid-template-columns:9rem 1fr;gap:.25rem 1rem;margin:0}} dt{{color:#777}} dd{{margin:0;overflow-wrap:anywhere}}
 .state{{font-size:.75rem;font-weight:600;padding:.1rem .5rem;border-radius:99px;margin-left:.4rem;vertical-align:middle}}
 .running{{background:#e2f5e6;color:#1d6b33}} .restarting{{background:#fde8e6;color:#9b2c20}} .not-configured{{background:#eee;color:#666}}
 @media (prefers-color-scheme:dark){{body{{background:#161614;color:#ddd}} section{{background:#1f1f1c;border-color:#333}}}}
</style>
<h1>stylebot</h1>
<p>Automated parody/style bots. Read-only status; refreshes every minute.</p>
{''.join(rows)}"""


def serve(port: int) -> None:
    bots = discover_bots()
    if not bots:
        raise SystemExit(f"No bot configs in {BOTS_DIR}/")
    for name, info in bots.items():
        if not info["configured"]:
            log.warning("Bot %s has no BSKY_HANDLE/BSKY_APP_PASSWORD; not starting it.", name)
    sup = Supervisor(bots)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, ctype: str) -> None:
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if self.path == "/status":
                self._send(200, json.dumps(sup.status(), indent=2), "application/json")
            elif self.path == "/healthz":
                ok = sup.healthy()
                self._send(200 if ok else 503, "ok\n" if ok else "unhealthy\n", "text/plain")
            elif self.path == "/":
                self._send(200, _page(sup.status()), "text/html; charset=utf-8")
            else:
                self._send(404, "not found\n", "text/plain")

        def log_message(self, *args):  # keep logs quiet
            pass

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Status page on :%d", port)
    try:
        while True:
            sup.tick()
            time.sleep(5)
    finally:
        sup.stop()
        server.shutdown()
