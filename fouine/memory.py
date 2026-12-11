"""A bot's private journal and running memory, so posts build on each other.

Each post is written together with its <subtext>: the everyday situation it is
secretly about, in the bot's own cast and code words. Both are appended to
data/journal-<bot>.jsonl. After every post the model also rewrites
data/memory-<bot>.md, a short summary of ongoing storylines, so later posts can
continue, react to or call back to earlier ones. Neither file is ever posted.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger(__name__)

MEMORY_CHARS = 1500

MEMORY_SYSTEM = """You keep the private memory of a parody/style bot's \
character: what's going on in their life, as told through their posts. You \
are given the current memory and the newest diary entry (the hidden subtext of \
a post, plus the post). Rewrite the memory to include it.

Keep several separate storylines (the character has multiple things going on), \
each with where it stands, how the character currently \
feels about each member of their cast, running bits and recent callbacks, \
small unresolved things that could come up again. Drop things that are \
finished or stale. Write in plain short notes, newest developments first. \
At most {limit} characters. Output only the memory between <memory> and \
</memory>."""


def _name() -> str:
    return os.environ.get("FOUINE_NAME", "default")


def journal_path() -> Path:
    return Path("data") / f"journal-{_name()}.jsonl"


def memory_path() -> Path:
    return Path("data") / f"memory-{_name()}.md"


def recent_entries(n: int = 8) -> list[dict]:
    path = journal_path()
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-n:]
    return [json.loads(line) for line in lines if line.strip()]


def memory_text() -> str:
    path = memory_path()
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def _ago(ts: float) -> str:
    h = (time.time() - ts) / 3600
    return f"{h * 60:.0f} min ago" if h < 1 else f"{h:.0f}h ago" if h < 48 else f"{h / 24:.0f} days ago"


def prompt_block(n: int = 8) -> str:
    """Memory + recent diary entries, for the post prompt."""
    mem = memory_text()
    entries = recent_entries(n)
    if not mem and not entries:
        return ("\nThe bot has no memory yet: this is the start of its story. "
                "Introduce a situation that later posts can continue.")
    parts = ["\nThe bot's private memory (never posted; readers only see the posts):"]
    if mem:
        parts.append(f"<memory>\n{mem}\n</memory>")
    if entries:
        parts.append("Its latest diary entries, oldest first:\n<diary>")
        for e in entries:
            parts.append(f"<entry when=\"{_ago(e['ts'])}\"><subtext>{e['subtext']}</subtext>"
                         f"<post>{e['post']}</post></entry>")
        parts.append("</diary>")
    return "\n".join(parts)


def extract_subtext(raw: str | None) -> str:
    if not raw:
        return ""
    m = re.search(r"<subtext>(.*?)</subtext>", raw, flags=re.S)
    return m.group(1).strip() if m else ""


def record(provider, subtext: str, post: str, notes: list[str] | None = None) -> None:
    """Append to the journal, then fold the entry into the running memory."""
    entry = {"ts": time.time(), "subtext": subtext, "post": post}
    if notes:
        entry["notes"] = notes
    path = journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    try:
        raw = provider.generate(
            MEMORY_SYSTEM.format(limit=MEMORY_CHARS),
            f"<memory>\n{memory_text() or '(empty)'}\n</memory>\n\n"
            f"<entry><subtext>{subtext}</subtext><post>{post}</post></entry>")
        m = re.search(r"<memory>(.*?)(?:</memory>|$)", raw or "", flags=re.S)
        if m and m.group(1).strip():
            memory_path().write_text(m.group(1).strip()[:MEMORY_CHARS * 2], encoding="utf-8")
    except Exception:
        log.warning("Couldn't update memory; the journal entry is still saved.", exc_info=True)


def too_similar(post: str, recent: list[str]) -> str | None:
    """Reject posts that open the same way or share most words with a recent one."""
    def words(t: str) -> list[str]:
        return re.findall(r"[a-z0-9']+", t.lower())
    w = words(post)
    opener = tuple(w[:3])
    bag = set(w)
    for r in recent:
        rw = words(r)
        if len(opener) == 3 and tuple(rw[:3]) == opener:
            return f"same opening as a recent post ({' '.join(opener)!r})"
        rb = set(rw)
        if bag and rb and len(bag & rb) / len(bag | rb) > 0.5:
            return "too close to a recent post"
    return None
