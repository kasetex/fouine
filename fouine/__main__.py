"""Fouine: post on Bluesky in the style of an account, with any LLM.

  python -m fouine [--bot NAME] pull                 download every post from SOURCE_HANDLE
  python -m fouine generate [-n 5]      print sample posts, publish nothing
  python -m fouine post                 publish one post
  python -m fouine replies [--dry-run]  answer pending replies once (rate limited)
  python -m fouine doctor [--live]      check config, provider, and (with --live) login
  python -m fouine serve [--port N]     run every bot in bots/ + a status page
  python -m fouine run                  post every MIN_HOURS..MAX_HOURS and answer
                                          replies every POLL_SECONDS, forever

Configuration: shared settings in .env; per-bot settings in bots/NAME.env
(selected with --bot NAME), which override .env.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import time
from pathlib import Path

from atproto import Client
from dotenv import load_dotenv

from . import archive, diary, memory, replies
from .prompt import build_prompt, clean, kaomoji_hint, select_examples
from .providers import get_provider

log = logging.getLogger("fouine")
PUBLIC_API = "https://public.api.bsky.app/xrpc"


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def archive_path() -> Path:
    return Path(env("ARCHIVE_PATH", f"data/{env('SOURCE_HANDLE')}.jsonl"))


def load_archive() -> list[archive.Post]:
    path = archive_path()
    if not path.exists():
        log.info("No archive at %s yet; pulling it now.", path)
        cmd_pull()
    return archive.load(path)


def recent_bot_posts(handle: str, n: int = 20, replies: bool = False) -> list[str]:
    feed = Client(base_url=PUBLIC_API).get_author_feed(
        actor=handle, limit=n, filter="posts_with_replies" if replies else "posts_no_replies")
    return [i.post.record.text for i in feed.feed if i.reason is None and getattr(i.post.record, "text", "")]


def make_post(posts: list[archive.Post], avoid: list[str],
              kaomoji_recent: list[str] | None = None,
              with_subtext: bool = False, revisit: bool = False):
    """Returns the post, or (post, subtext) with with_subtext."""
    from .prompt import SUBTEXT
    provider = get_provider()
    use_memory = env("MEMORY_ENABLED", "true").lower() == "true"
    kaomoji_recent = avoid if kaomoji_recent is None else kaomoji_recent
    all_texts = {p.text.strip().lower() for p in posts}
    feedback = ""
    # decide once per post, so a rejected diary attempt retries as a diary post
    diary_block = diary.prompt_block() if use_memory else ""
    use_diary = bool(diary_block) and (revisit or random.random() < float(env("DIARY_POST_RATE", "0.85")))
    for attempt in range(1, 5):
        examples = select_examples(
            posts,
            recent=int(env("RECENT_EXAMPLES", "40")),
            sampled=int(env("RANDOM_EXAMPLES", "60")),
            include_replies=env("INCLUDE_REPLIES", "false").lower() == "true",
        )
        originals = [p.text.strip() for p in posts if not p.is_reply and p.text.strip()]
        shape = random.choice(originals) if originals else None  # vary length/format
        hint = kaomoji_hint(posts, kaomoji_recent)
        if not use_diary and random.random() >= float(env("PEOPLE_POST_RATE", "0.15")):
            rare = os.environ.get("RARE_CAST", "").strip()
            if rare:
                hint += (f"\nThis post must NOT mention or allude to: {rare}. "
                         "Other cast members are fine.")
        if use_memory:
            from .prompt import DIARY_DIRECTION, DIARY_REVISIT_DIRECTION, pick_direction
            direction = (DIARY_REVISIT_DIRECTION if use_diary and revisit
                         else DIARY_DIRECTION if use_diary else pick_direction())
            hint = memory.prompt_block() + diary_block + "\n" + hint + "\n" + direction + feedback
        system, prompt = build_prompt(examples, avoid, shape, hint)
        if use_memory:
            system += "\n" + SUBTEXT
        raw = provider.generate(system, prompt)
        post, reason = clean(raw, all_texts)
        if post:
            reason = memory.too_similar(post, avoid + [e["post"] for e in memory.recent_entries(12)])
            if not reason and use_memory:
                reason = diary.too_literal(post, diary.recent_notes())
                if reason:
                    feedback = (f"\nA previous attempt was rejected: {post!r} is {reason}. "
                                "Go further sideways this time.")
            if not reason:
                subtext = memory.extract_subtext(raw)
                notes = diary.note_ids_from(raw) if use_diary else []
                return (post, subtext, notes) if with_subtext else post
            post = None
        log.info("Attempt %d rejected: %s", attempt, reason)
    return (None, "", []) if with_subtext else None


# ---------------------------------------------------------------- commands ---

def cmd_pull(_args=None) -> None:
    posts = archive.pull_posts(env("SOURCE_HANDLE"))
    path = archive_path()
    archive.save(posts, path)
    originals = sum(1 for p in posts if not p.is_reply)
    log.info("Saved %d posts (%d originals, %d replies) to %s",
             len(posts), originals, len(posts) - originals, path)


def cmd_generate(args) -> None:
    posts = load_archive()
    for _ in range(args.n):
        print(f"---\n{make_post(posts, avoid=[])}")
    print("---")


def find_pds(handle: str) -> str | None:
    """The PDS that hosts `handle`, so self-hosted accounts log in at home."""
    try:
        from atproto import IdResolver
        resolver = IdResolver()
        did = resolver.handle.resolve(handle)
        return resolver.did.resolve_atproto_data(did).pds if did else None
    except Exception:
        log.warning("Couldn't resolve the PDS for %s; using bsky.social.", handle)
        return None


def login() -> Client:
    handle = env("BSKY_HANDLE").strip().lstrip("@")
    pds = os.environ.get("BSKY_PDS") or find_pds(handle)
    client = Client(base_url=pds or None)
    client.login(handle, env("BSKY_APP_PASSWORD").strip())
    log.info("Logged in as %s via %s", handle, pds or "bsky.social")
    return client


def cmd_post(_args=None, client: Client | None = None, revisit: bool = False) -> str | None:
    revisit = revisit or bool(getattr(_args, "revisit", False))
    client = client or login()
    handle = env("BSKY_HANDLE").strip().lstrip("@")
    try:
        everything = recent_bot_posts(handle, n=30, replies=True)
    except Exception:
        everything = []
    post, subtext, notes = make_post(load_archive(), avoid=recent_bot_posts(handle),
                              kaomoji_recent=everything, with_subtext=True, revisit=revisit)
    if not post:
        log.error("No usable post generated this round.")
        return None
    result = client.send_post(text=post, langs=["en"])
    log.info("Posted: %s (%s)", post, result.uri)
    if subtext:
        log.info("Subtext: %s", subtext)
    if notes:
        log.info("From diary note(s): %s", ", ".join(notes))
    if env("MEMORY_ENABLED", "true").lower() == "true":
        memory.record(get_provider(), subtext, post, notes)
    diary.mark_used(notes)
    return post


def state_path() -> Path:
    return Path(env("STATE_PATH", f"data/state-{env('BSKY_HANDLE')}.json"))


def replies_enabled() -> bool:
    return env("REPLIES_ENABLED", "true").lower() == "true"


def cmd_replies(args, client: Client | None = None) -> None:
    client = client or login()
    replies.poll(client, get_provider(), load_archive(), state_path(),
                 dry_run=getattr(args, "dry_run", False))


def next_scheduled(after: float, hours: str, tz: str) -> float:
    """Next top-of-the-hour time after `after` whose local hour is in `hours`.

    `hours` is "START-END" in local time, inclusive, where 24 means midnight:
    "8-24" posts at 8:00, 9:00, ... 23:00 and 0:00.
    """
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    start, end = (int(x) for x in hours.split("-"))
    allowed = {h % 24 for h in range(start, end + 1)}
    t = datetime.fromtimestamp(after, ZoneInfo(tz)).replace(minute=0, second=0, microsecond=0)
    for _ in range(49):
        t = (t + timedelta(hours=1)).astimezone(ZoneInfo(tz))  # DST-safe
        if t.hour in allowed:
            return t.timestamp()
    raise SystemExit(f"POST_HOURS={hours!r} never matches")


def next_in_window(after: float, window: str, per_day: str, tz: str) -> float:
    """A random time after `after` that gives about `per_day` posts per day,
    all inside the local-time `window` ("START-END", 24 = midnight)."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    start, end = (int(x) for x in window.split("-"))
    lo, hi = (float(x) for x in per_day.split("-")) if "-" in per_day else (float(per_day),) * 2
    span = (end - start) * 3600
    gap = span / random.uniform(lo, hi) * random.uniform(0.9, 1.1)
    zone = ZoneInfo(tz)
    cand = datetime.fromtimestamp(after + gap, zone)
    day_start = cand.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=start)
    day_end = day_start + timedelta(seconds=span)
    if day_start <= cand < day_end:
        return cand.timestamp()
    # outside the window: first post of the next window, somewhat after it opens
    nxt = day_start if cand < day_start else day_start + timedelta(days=1)
    nxt = nxt.astimezone(zone)  # DST-safe
    return nxt.timestamp() + random.uniform(0, span / hi * 0.6)


def extras_path() -> Path:
    return Path("data") / f"extra-{os.environ.get('FOUINE_NAME', 'default')}.json"


def load_extras() -> list[dict]:
    p = extras_path()
    return json.loads(p.read_text()) if p.exists() else []


def cmd_extra(args) -> None:
    """Queue N extra posts spread from now until UNTIL o'clock (local POST_TZ)."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(env("POST_TZ", "America/Chicago"))
    now = datetime.now(zone)
    end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=args.until)
    if end <= now + timedelta(minutes=30):
        raise SystemExit(f"Nothing left of today before {args.until}:00.")
    start = now + timedelta(minutes=15)
    slot = (end - start) / args.n
    queue = load_extras()
    for i in range(args.n):
        at = start + slot * i + slot * random.uniform(0.15, 0.85)
        queue.append({"at": at.timestamp(), "revisit": args.revisit})
    queue.sort(key=lambda x: x["at"])
    extras_path().parent.mkdir(parents=True, exist_ok=True)
    extras_path().write_text(json.dumps(queue))
    for x in queue:
        print(datetime.fromtimestamp(x["at"], zone).strftime("%a %-I:%M %p"),
              "(revisit)" if x.get("revisit") else "")


def cmd_run(_args) -> None:
    client = login()
    lo, hi = float(env("MIN_HOURS", "3")), float(env("MAX_HOURS", "8"))
    schedule = os.environ.get("POST_HOURS")  # e.g. "8-24": hourly, on the hour
    window = os.environ.get("POST_WINDOW")    # e.g. "8-24" with POSTS_PER_DAY="4-6"
    per_day = env("POSTS_PER_DAY", "5")
    tz = env("POST_TZ", "America/Chicago")
    refresh_days = float(env("REFRESH_DAYS", "7"))
    poll_s = float(env("POLL_SECONDS", "120"))
    next_post = time.time()  # post once at startup
    status_file = Path("data") / f"status-{os.environ.get('FOUINE_NAME', 'default')}.json"
    status = json.loads(status_file.read_text()) if status_file.exists() else {}
    if window and status.get("next_post_at", 0) > time.time():
        next_post = status["next_post_at"]
    elif window:
        next_post = next_in_window(time.time(), window, per_day, tz)
    elif schedule:
        next_post = next_scheduled(time.time(), schedule, tz)
    elif status.get("next_post_at", 0) > time.time():
        next_post = status["next_post_at"]  # don't double-post after a restart
    while True:
        try:
            path = archive_path()
            if not path.exists() or time.time() - path.stat().st_mtime > refresh_days * 86400:
                cmd_pull()
            if time.time() >= next_post:
                text = cmd_post(client=client)
                if text:
                    status.update(last_post_at=time.time(), last_post_text=text)
                next_post = (next_in_window(time.time(), window, per_day, tz) if window
                             else next_scheduled(time.time(), schedule, tz) if schedule
                             else time.time() + random.uniform(lo, hi) * 3600)
                log.info("Next post in %.1f hours", (next_post - time.time()) / 3600)
            if diary.enabled():
                try:
                    diary.poll(client, get_provider())
                    status.pop("diary_error", None)
                except Exception as exc:
                    if not status.get("diary_error"):
                        log.warning("Couldn't read diary DMs: %s", exc)
                    status["diary_error"] = f"{type(exc).__name__}: {exc}"[:200]
            extras = load_extras()
            due = [x for x in extras if x["at"] <= time.time()]
            if due:  # one extra post per cycle; the rest wait for later cycles
                extras.remove(due[0])
                extras_path().write_text(json.dumps(extras))
                text = cmd_post(client=client, revisit=bool(due[0].get("revisit")))
                if text:
                    status.update(last_post_at=time.time(), last_post_text=text)
            if replies_enabled():
                cmd_replies(None, client=client)
            status["last_error"] = None
        except Exception as exc:
            log.exception("Cycle failed; trying again next cycle.")
            status["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
        status["next_post_at"] = next_post
        if diary.enabled():
            status["diary_entries"] = len(diary.entries())
        status["replies_last_hour"] = (
            replies.ReplyState(state_path()).sent_last_hour() if state_path().exists() else 0)
        status["extra_posts"] = sorted(x["at"] for x in load_extras())
        status["updated_at"] = time.time()
        status_file.parent.mkdir(parents=True, exist_ok=True)
        status_file.write_text(json.dumps(status))
        wake = min([next_post] + [x["at"] for x in load_extras()])
        time.sleep(max(1, min(poll_s, wake - time.time())))  # post on time


def cmd_serve(args) -> None:
    from .serve import serve
    serve(args.port)


def cmd_doctor(args) -> None:
    """Validate bot configuration, provider setup, and optionally live connections."""
    ok = True

    def report(passed: bool, label: str, detail: str = "") -> None:
        nonlocal ok
        if not passed:
            ok = False
        tag = "OK  " if passed else "FAIL"
        print(f"[{tag}] {label}" + (f": {detail}" if detail else ""))

    name = os.environ.get("FOUINE_NAME", "default")
    print(f"Checking Fouine bot: {name}")

    for key in ("SOURCE_HANDLE", "BSKY_HANDLE", "BSKY_APP_PASSWORD"):
        val = os.environ.get(key, "").strip()
        is_placeholder = val in ("", "someone.bsky.social", "someonebot.bsky.social", "xxxx-xxxx-xxxx-xxxx")
        shown = "(set)" if key == "BSKY_APP_PASSWORD" and not is_placeholder else (val or "missing")
        report(not is_placeholder, key, shown if not is_placeholder else "missing or placeholder")

    provider_name = os.environ.get("LLM_PROVIDER", "").strip()
    report(bool(provider_name), "LLM_PROVIDER", provider_name or "missing")

    provider = None
    if provider_name:
        try:
            provider = get_provider()
            report(True, "Provider load", type(provider).__name__)
        except BaseException as exc:
            report(False, "Provider load", str(exc))

    src = os.environ.get("SOURCE_HANDLE", "").strip()
    if src:
        path = Path(os.environ.get("ARCHIVE_PATH", f"data/{src}.jsonl"))
        if path.exists():
            count = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            print(f"[OK  ] Archive: {path} ({count} posts)")
        else:
            print(f"[INFO] Archive: not pulled yet ({path}); run `fouine --bot {name} pull`")

    ctx_path = Path(os.environ.get("BOT_CONTEXT_FILE") or f"bots/{name}.context.md")
    if ctx_path.exists():
        print(f"[OK  ] Context file: {ctx_path}")
    else:
        print(f"[INFO] Context file: none ({ctx_path}, optional)")

    if getattr(args, "live", False):
        if provider is not None:
            try:
                reply = provider.generate("Reply with the single word OK.", "Ping")
                report(bool(reply and reply.strip()), "LLM live check", (reply or "").strip()[:60])
            except Exception as exc:
                report(False, "LLM live check", f"{type(exc).__name__}: {exc}")
        if os.environ.get("BSKY_HANDLE") and os.environ.get("BSKY_APP_PASSWORD"):
            try:
                client = login()
                report(True, "Bluesky login", os.environ["BSKY_HANDLE"].strip())
                if diary.enabled():
                    try:
                        client.with_bsky_chat_proxy().chat.bsky.convo.list_convos({"limit": 1})
                        report(True, "Bluesky DM access", "enabled for DIARY_FROM")
                    except Exception as exc:
                        report(False, "Bluesky DM access", f"{type(exc).__name__}: {exc}")
            except Exception as exc:
                report(False, "Bluesky login", f"{type(exc).__name__}: {exc}")

    if not ok:
        raise SystemExit(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(prog="fouine", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bot", help="load bots/BOT.env (overrides .env)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pull", help="download every post from SOURCE_HANDLE").set_defaults(fn=cmd_pull)
    g = sub.add_parser("generate", help="print sample posts without publishing")
    g.add_argument("-n", type=int, default=3)
    g.set_defaults(fn=cmd_generate)
    p = sub.add_parser("post", help="publish one post")
    p.add_argument("--revisit", action="store_true", help="revisit a diary note already posted about")
    p.set_defaults(fn=cmd_post)
    ex = sub.add_parser("extra", help="queue extra posts for the rest of today (run loop posts them)")
    ex.add_argument("-n", type=int, default=3)
    ex.add_argument("--until", type=int, default=24, help="last hour, local time (24 = midnight)")
    ex.add_argument("--revisit", action="store_true", help="revisit diary notes already posted about")
    ex.set_defaults(fn=cmd_extra)
    r = sub.add_parser("replies", help="answer pending replies once (rate limited)")
    r.add_argument("--dry-run", action="store_true", help="print replies instead of posting")
    r.set_defaults(fn=cmd_replies)
    sub.add_parser("run", help="post and reply on a loop").set_defaults(fn=cmd_run)
    doc = sub.add_parser("doctor", help="validate config, provider, and (with --live) login")
    doc.add_argument("--live", action="store_true", help="also test live LLM and Bluesky login")
    doc.set_defaults(fn=cmd_doctor)
    sv = sub.add_parser("serve", help="run all bots in bots/ plus a status page")
    sv.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8787")))
    sv.set_defaults(fn=cmd_serve)

    args = parser.parse_args()
    if args.bot:
        bot_env = Path("bots") / f"{args.bot}.env"
        if not bot_env.exists():
            raise SystemExit(f"No such bot config: {bot_env}")
        load_dotenv(bot_env, override=True)
        os.environ["FOUINE_NAME"] = args.bot
    load_dotenv()  # shared defaults; never overrides what's already set
    args.fn(args)


if __name__ == "__main__":
    main()
