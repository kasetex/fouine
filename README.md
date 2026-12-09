# Fouine

Posts on Bluesky in the style of one or more accounts, using whichever LLM
you point it at. Each bot = one source account + one bot account, configured
in `bots/<name>.env`. Currently runs `dumbfitch` (fern, imitating
dumbfitch.bsky.social).

## How it works
1. **`pull`** downloads the account's entire repo from its PDS
   (`com.atproto.sync.getRepo`), so it gets every post ever made, not just
   what the feed API pages back. Saved to `data/<handle>.jsonl`.
2. Each post gets a prompt built from the 40 newest originals plus 60 random
   older ones (both configurable).
3. The prompt goes to a **provider**, which turns it into text.
4. The output is cleaned (pulls text out of `<post>` tags, strips `<think>`
   blocks, removes `@` pings, rejects anything over 300 chars, copied
   verbatim, containing `BANNED_TEXT`, or too close to a recent post) and
   published from the bot account.

Each post also copies the length and shape of one random real post, avoids
the kaomoji the bot used recently, and (with `PEOPLE_POST_RATE`) only
mentions `RARE_CAST` in a fraction of posts.

## Background, memory and diary
- **`bots/<name>.context.md`** (optional, gitignored): who's who, nicknames,
  running jokes and rules. Added to every post and reply prompt. See
  `bots/example.context.md`.
- **Memory**: every post is written with a private `<subtext>` (what it's
  really about). Both go to `data/journal-<name>.jsonl`, and the model keeps
  `data/memory-<name>.md`, a running summary of storylines, so posts continue
  and call back to each other. Each post rolls whether to continue a thread,
  start a new one, or do a one-off. `MEMORY_ENABLED=false` turns it off.
- **Diary**: DMs to the bot from accounts in `DIARY_FROM` are saved to
  `data/diary-<name>.jsonl` (never answered or posted). Posts see the last
  `DIARY_DAYS` (7) of notes, each marked new or already posted about, plus a
  weekly summary. `DIARY_POST_RATE` (0.85) of posts are based on a note
  (new ones first), encoded indirectly; posts that reuse a note's words are
  rejected and retried. Used notes are tracked in
  `data/diary-used-<name>.json`. `post --revisit` / `extra --revisit` instead
  come back to a note already posted about, from a new angle. Needs an app
  password with DM access.

## Schedule
| setting | |
|---|---|
| `POST_WINDOW=8-24` + `POSTS_PER_DAY=4-6` | random times inside a daily window |
| `POST_HOURS=8-24` | every hour, on the hour, inside the window |
| `MIN_HOURS` / `MAX_HOURS` | otherwise: random gap (default 3–8 h) |
| `POST_TZ` | time zone for the above (default `America/Chicago`) |

## Setup
```bash
python3 -m venv .venv            # Ubuntu may need: sudo apt install python3.12-venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env             # shared: LLM provider, keys, schedule
$EDITOR bots/dumbfitch.env       # each bot's handle + app password
```
To add another bot, copy `bots/example.env` to `bots/<name>.env`. Anything in a
bot file overrides `.env`, so a bot can use a different model too.
Use a **separate** Bluesky account for the bot, with an app password, and say
in its bio that it's an automated style bot of the source account.

## Commands
```bash
.venv/bin/python -m fouine --bot dumbfitch pull           # (re)download all posts
.venv/bin/python -m fouine --bot dumbfitch generate -n 5  # preview, no login needed
.venv/bin/python -m fouine --bot dumbfitch post           # publish one post
.venv/bin/python -m fouine --bot dumbfitch extra -n 5 --revisit  # queue 5 extra posts for the rest of today
.venv/bin/python -m fouine --bot dumbfitch replies --dry-run  # preview replies
.venv/bin/python -m fouine --bot dumbfitch run            # post + reply, forever
```

## Providers
Set `LLM_PROVIDER`:

| value | what | key env vars |
|---|---|---|
| `anthropic` | Claude | `ANTHROPIC_API_KEY`, `LLM_MODEL` |
| `openai` + `LLM_BASE_URL=https://api.deepseek.com` | DeepSeek (configured: `deepseek-flash`, effort `low`) | `LLM_MODEL`, `LLM_API_KEY`, `LLM_EFFORT` |
| `openai` | any OpenAI-compatible API: OpenAI, Ollama, LM Studio, OpenRouter, Groq, vLLM… | `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` |
| `command` | any CLI; prompt on stdin, post on stdout | `LLM_COMMAND` |
| `pkg.module:Class` | your own code | whatever you want |

### Adding your own
Write any class with these two methods, then set `LLM_PROVIDER=myprovider:MyProvider`
(the module just has to be importable):
```python
class MyProvider:
    @classmethod
    def from_env(cls):
        return cls()

    def generate(self, system: str, prompt: str) -> str | None:
        # return the post text, or None if the model declined
        ...
```

## Replies
`run` checks the bot's notifications every `POLL_SECONDS` (120) and answers
replies and mentions in voice (and likes the ones it enjoys; `ALWAYS_LIKE`
lists handles it always likes, `LIKES_ENABLED=false` turns likes off), using the source account's own replies as
examples and the thread (up to 8 messages back) as context. Limits, per bot:

| setting | default | |
|---|---|---|
| `REPLIES_PER_HOUR` | 4 | sliding one-hour window; extras wait for the next poll |
| `MAX_REPLIES_PER_THREAD` | 3 | stops bot-vs-bot loops |
| `REPLY_MAX_AGE_HOURS` | 6 | older notifications are dropped, not answered late |

The model can decline (spam, hostility, prompt-injection attempts) and says
yes if someone sincerely asks whether it's a bot. On first start the existing
backlog is marked handled, not answered. State lives in
`data/state-<bot handle>.json`; set `REPLIES_ENABLED=false` to turn it off.

## Run in Docker (deployed on ratmom at /srv/fouine/src)
One container runs every configured bot in `bots/` (each as its own process,
restarted with backoff if it crashes) plus a read-only status page on :8787:
`/` (page), `/status` (JSON), `/healthz` (used by the Docker healthcheck).
Bots without a handle + app password show as "not configured" and don't start.

On ratmom, `/srv/fouine/src` is a checkout of this repo, run as the `fouine`
stack (see the ratmom-devops repo):
```bash
cd /srv/fouine/src && git pull      # deploy: pull, then rebuild
rstack fouine up -d --build         # build + start
rstack fouine logs -f               # watch
rstack fouine restart               # after editing .env or bots/*.env
```
Elsewhere, plain `docker compose up -d --build` in the checkout does the same.
`.env` and `bots/` are mounted read-only; `data/` (archives, reply state,
status) persists on the host. Watchtower is told to leave this container alone.
