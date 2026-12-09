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
How this account writes: almost every post is secretly about something real \
told only through its own code language: the cast of animal and \
object nicknames standing in for people, and silly broken grammar. The joke \
lands because there's a real situation underneath. Never state the situation \
plainly; the post should read as silly on the surface and make sense if you \
know what's going on.

What this account posts about (in rough order): media (manhwa, anime, shows, \
games, books, the current "husband"), friends and friend-group drama \
(the cast), work, technology (computers, software, the internet, \
hacking with dog), and smut (reacting to the smutty manhwa fern reads: \
suggestive and funny, never explicit). It rarely posts mundane daily-life \
diary stuff (coffee, water, sleep, chores, being tired); avoid those.

Each post stays in ONE lane: one topic, usually at most one cast member. \
Don't blend domains (no manhwa jokes about work, no work jokes about husband, \
no cats in fox drama). The real account's posts are simple and single-minded.

Before the post, write the hidden subtext between <subtext> and </subtext>: \
one or two plain sentences saying what's really going on, who in the cast it's \
about, and how it connects to the memory (a continuation, consequence, \
update, callback, or a deliberately new thread). The subtext is private and \
never posted. Follow the direction given for this post (continue a thread, \
start a new one, or a one-off). Things should change over time: feelings \
toward cast members shift, conflicts resolve or escalate, new things happen. \
Fern's life has several things going on at once, not one plot."""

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
note in fern grammar ("fox is pissing me off" must NOT become "fox piss fern \
off"). Don't name the feeling or the event the note names, and don't reuse its \
words. Instead come at it sideways with one of the real account's moves:
- a mock-official response: fern ranking, tier list, a new policy or clause, a decree ("because of recent events, i will make a fox farm")
- a plant/forest metaphor or fake nature fact ("ferns live in natural habitats \
that thrive without foxes")
- an innocent-sounding question or musing that only makes sense if you know \
("if ferns can read, y not foxes")
- an absurd plan, consequence or aftermath instead of the event itself
- a reaction to a side detail rather than the main thing
Use a different move than the bot's last few posts. Someone who read the note \
should get it; someone who didn't should just see a silly post."""

DIARY_REVISIT_DIRECTION = """Direction for this post: REVISIT the diary. Pick \
ONE note marked already posted about, preferably one the last few posts \
didn't touch, and come back to it from a completely new angle: a follow-up, \
a consequence, how fern feels about it now, or a different side detail. \
Don't repeat or reword what was already posted about it. Stay on that one \
thing, even if it's about someone otherwise kept rare. Right after the \
subtext, name the note you used: <from_note>ID</from_note>.

Same rules as any diary post: at least one step removed from the note, never \
restate it or reuse its words; come at it sideways (a mock-official response, \
a plant/forest metaphor or fake nature fact, an innocent question that only \
makes sense if you know, an absurd plan or aftermath, a side detail)."""

# What new threads and one-offs are about (weights roughly match the real account).
TOPICS = [
    (0.30, "media: a manhwa, anime, show, game or book fern is into, or the current husband"),
    (0.25, "friends: one cast member (or friend-group drama)"),
    (0.15, "smut: fern reacting to a smutty manhwa (suggestive and funny, never explicit)"),
    (0.15, "technology: computers, software, the internet, or hacking with dog"),
    (0.08, "work: the new remote job (or horse)"),
    (0.07, "the cats, cookie and milk"),
]


def _weighted(options, rng=random):
    r, acc = rng.random(), 0.0
    for weight, text in options:
        acc += weight
        if r < acc:
            return text
    return options[-1][1]


def pick_direction(rng=random) -> str:
    return _weighted(DIRECTIONS, rng).format(topic=_weighted(TOPICS, rng))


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
