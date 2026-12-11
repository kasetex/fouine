"""Model-agnostic prompt building and output cleanup."""

from __future__ import annotations

import os
import random
import re
from pathlib import Path

from .archive import Post

MAX_CHARS = 300  # Bluesky limit (counted in graphemes; chars is the stricter bound)

SYSTEM = """You write posts for a clearly-labeled parody/style bot on Bluesky \
that imitates the posting style of one account.

Match the voice of the example posts: length, capitalization, punctuation, \
humor, recurring topics, and rhythm. Write something new; never copy or lightly \
reword an example. Don't @mention anyone, don't make claims about real private \
people, and don't claim to be the real person.

Put the post between <post> and </post>. Hard limit: {limit} characters."""

SUBTEXT = """
How this bot writes: almost every post has a real situation, thought, or \
feeling underneath, told in the source account's own voice, humor, and \
recurring themes (using any nicknames, code words, or rules in <context> if \
provided). Keep each post focused on ONE lane: one topic, usually at most one \
person or thread, rather than cramming unrelated ideas together.

Before the post, write the hidden subtext between <subtext> and </subtext>: \
one or two plain sentences saying what's really going on, who it's about, and \
how it connects to the memory (a continuation, consequence, update, callback, \
or a deliberately new thread). The subtext is private and never posted. Follow \
the direction given for this post (continue a thread, start a new one, or a \
one-off). Things should change over time: feelings shift, conflicts resolve or \
escalate, and new things happen. The character has several things going on at \
once, not just one plot."""

DIRECTIONS = [
    (0.35, "Direction for this post: CONTINUE a storyline from the memory, but not "
           "the one the last two posts were about if there's another. Move it "
           "forward (a development, a consequence, a resolution), don't restate it."),
    (0.40, "Direction for this post: START A NEW thread about {topic}. Stay on "
           "that topic only. Don't mention the storylines from the last few posts."),
    (0.25, "Direction for this post: a ONE-OFF passing thought or reaction about "
           "{topic}, still with something real underneath. Stay on that topic only; "
           "not part of any storyline in the memory."),
]

DIARY_DIRECTION = """Direction for this post: base it on the diary. Pick ONE \
note, strongly preferring one marked NEW (newest NEW notes first). Only if \
every note is already posted about, move one forward or come at it from a new \
angle. Stay on that one thing, even if it's about someone otherwise kept rare. \
Right after the subtext, name the note you used: <from_note>ID</from_note>.

The post must be at least one step removed from the note. Never restate the \
note directly, don't name the feeling or the event the note names, and don't \
reuse its words. Instead come at it sideways in the account's voice using one \
of these moves:
- a mock-official response: a ranking, tier list, new policy, clause, or decree
- a metaphor, bit, or fake fact that mirrors the situation
- an innocent-sounding question or musing that only makes sense if you know
- an absurd plan, consequence, or aftermath instead of the event itself
- a reaction to a tiny side detail rather than the main thing
Use a different move than the bot's last few posts. Someone who read the note \
should get it; someone who didn't should just see a normal in-voice post."""

DIARY_REVISIT_DIRECTION = """Direction for this post: REVISIT the diary. Pick \
ONE note marked already posted about, preferably one the last few posts \
didn't touch, and come back to it from a completely new angle: a follow-up, \
a consequence, how they feel about it now, or a different side detail. \
Don't repeat or reword what was already posted about it. Stay on that one \
thing, even if it's about someone otherwise kept rare. Right after the \
subtext, name the note you used: <from_note>ID</from_note>.

Same rules as any diary post: at least one step removed from the note, never \
restate it or reuse its words; come at it sideways (a mock-official response, \
a metaphor or bit, an innocent question that only makes sense if you know, an \
absurd plan or aftermath, or a side detail)."""

# Default themes for new threads and one-offs. Override per bot via BOT_TOPICS
# (pipe-separated, optional "weight:description" prefix, e.g. "0.4:media|0.6:work").
TOPICS = [
    (0.30, "media, hobbies, or interests the account regularly posts about"),
    (0.25, "friends, relationships, or social situations"),
    (0.20, "work, projects, or everyday frustrations"),
    (0.15, "a passing observation, opinion, or niche fixation"),
    (0.10, "a small everyday moment or pet peeve"),
]


def configured_topics() -> list[tuple[float, str]]:
    """Parse BOT_TOPICS if set, else fall back to TOPICS."""
    raw = os.environ.get("BOT_TOPICS", "").strip()
    if not raw:
        return TOPICS
    parsed: list[tuple[float, str]] = []
    for item in raw.split("|"):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            head, rest = item.split(":", 1)
            try:
                weight = float(head.strip())
                if weight > 0 and rest.strip():
                    parsed.append((weight, rest.strip()))
                    continue
            except ValueError:
                pass
        parsed.append((1.0, item))
    if not parsed:
        return TOPICS
    total = sum(w for w, _ in parsed)
    return [(w / total, desc) for w, desc in parsed]


def _weighted(options, rng=random):
    r, acc = rng.random(), 0.0
    for weight, text in options:
        acc += weight
        if r < acc:
            return text
    return options[-1][1]


def pick_direction(rng=random) -> str:
    return _weighted(DIRECTIONS, rng).format(topic=_weighted(configured_topics(), rng))


def bot_context() -> str:
    """Extra per-bot background (people, nicknames, running jokes).

    Read from BOT_CONTEXT_FILE, else bots/<bot name>.context.md if it exists.
    """
    name = os.environ.get("FOUINE_NAME", "default")
    path = Path(os.environ.get("BOT_CONTEXT_FILE") or f"bots/{name}.context.md")
    if not path.exists():
        return ""
    text = path.read_text().strip()
    return f"\n\nBackground for this bot (use it when relevant):\n<context>\n{text}\n</context>" if text else ""


KAOMOJI = re.compile(r"[(（૮ʕ][^()（）\n]{1,24}[)）აʔ]")


def kaomojis(text: str) -> list[str]:
    """Kaomoji-like bits: bracketed runs containing at least one non-ASCII char."""
    return [m for m in KAOMOJI.findall(text) if re.search(r"[^\x00-\x7f]", m)]


def kaomoji_hint(posts: list[Post], recent: list[str], k: int = 6) -> str:
    """Steer away from the bot's recent kaomojis, toward a random few real ones."""
    used = list(dict.fromkeys(m for t in recent for m in kaomojis(t)))
    banned = set(filter(None, os.environ.get("BANNED_TEXT", "").split("|")))
    pool = list({m for p in posts for m in kaomojis(p.text)} - set(used) - banned)
    picks = random.sample(pool, k=min(k, len(pool)))
    if not used and not picks:
        return ""
    out = "\nKaomoji variety:"
    if used:
        out += " the bot used these recently, so don't use any of them: " + "  ".join(used) + "."
    if picks:
        out += (" If this post has a kaomoji (most don't need one), pick one of these "
                "or invent a different one: " + "  ".join(picks) + ".")
    return out


def select_examples(posts: list[Post], recent: int, sampled: int, include_replies: bool) -> list[str]:
    """Latest `recent` posts (current voice) + `sampled` random older ones (range)."""
    pool = [
        p for p in posts
        if p.text.strip() and (include_replies or not p.is_reply)
    ]
    pool.sort(key=lambda p: p.created_at)
    newest, older = pool[-recent:] if recent else [], pool[:-recent] if recent else pool
    picked = newest + random.sample(older, k=min(sampled, len(older)))
    random.shuffle(picked)
    return [p.text.strip() for p in picked]


def build_prompt(examples: list[str], avoid: list[str], shape: str | None = None,
                 hint: str = "") -> tuple[str, str]:
    parts = ["Example posts from the account:\n<examples>"]
    parts += [f"<example>{t}</example>" for t in examples]
    parts.append("</examples>")
    if avoid:
        parts.append(
            "\nThe bot posted these recently. Don't repeat their ideas, and don't reuse "
            "their format either (lists, dialogues, schedules, ratings), their openers, "
            "their endings, or their emoji/emoticons:\n<recent>")
        parts += [f"<example>{t}</example>" for t in avoid]
        parts.append("</recent>")
    if shape:
        lines = shape.count("\n") + 1
        parts.append(
            f"\nFor this post, match the length and shape of this real post: about "
            f"{len(shape)} characters, {'one line' if lines == 1 else f'{lines} lines'}. "
            f"Take only its shape, not its content:\n<shape>{shape}</shape>")
    if hint:
        parts.append(hint)
    parts.append("\nWrite one new post.")
    return SYSTEM.format(limit=MAX_CHARS) + bot_context(), "\n".join(parts)


def clean(raw: str | None, all_texts: set[str]) -> tuple[str | None, str]:
    """Return (post, reason). post is None if the output is unusable."""
    if not raw:
        return None, "empty or declined"
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)  # reasoning models
    m = re.search(r"<post>(.*?)(?:</post>|$)", text, flags=re.S)
    if m:
        text = m.group(1)
    text = text.strip()
    if len(text) > 1 and text[0] in '"“' and text[-1] in '"”' and text.count('"') + text.count("“") + text.count("”") == 2:
        text = text[1:-1].strip()  # only unwrap a post wrapped in one pair of quotes
    text = re.sub(r"(?<!\w)@([\w.-]+)", r"\1", text)  # never ping anyone
    if not text:
        return None, "empty after cleanup"
    if len(text) > MAX_CHARS:
        return None, f"too long ({len(text)} chars)"
    for banned in filter(None, os.environ.get("BANNED_TEXT", "").split("|")):
        if banned in text:
            return None, f"contains banned text {banned!r}"
    if text.lower() in all_texts:
        return None, "copied a real post verbatim"
    return text, "ok"
