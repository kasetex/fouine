<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/fouine-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/fouine.svg">
    <img src="assets/fouine.svg" alt="Fouine logo" width="180">
  </picture>

  <h1>Fouine</h1>

  <p>
    Bluesky style bots powered by whichever LLM you want to plug in.<br>
    Currently running <code>dumbfitch</code> (fern, after <code>dumbfitch.bsky.social</code>).
  </p>

  <p>
    <a href="#how-it-works">How it works</a> &middot;
    <a href="#setup">Setup</a> &middot;
    <a href="#commands">Commands</a> &middot;
    <a href="#providers">Providers</a> &middot;
    <a href="#replies">Replies</a> &middot;
    <a href="#docker">Docker</a>
  </p>
</div>

---

Each bot pairs one source Bluesky account with one bot account, configured in `bots/<name>.env`.

## How it works

1. **`pull`** downloads the source account's full repo directly from its PDS (`com.atproto.sync.getRepo`) into `data/<handle>.jsonl`. Pulling the repo instead of paging the feed API gives you every post ever made.
2. When it is time to post, Fouine builds a prompt from the 40 newest original posts plus 60 random older ones (both configurable). Each draft also borrows the length and rough shape of a random real post, steers clear of kaomoji the bot used recently, and only brings up `RARE_CAST` at `PEOPLE_POST_RATE`.
3. The prompt goes to your configured **provider**, which returns raw text.
4. Fouine cleans up the output before posting:
   - extracts the text inside `<post>` tags and strips `<think>` blocks
   - removes `@` pings
   - rejects drafts over 300 characters, verbatim copies, anything matching `BANNED_TEXT`, or anything too close to a recent post

## Context, memory, and diary

### Background context

Drop an optional `bots/<name>.context.md` file (gitignored; see [`bots/example.context.md`](bots/example.context.md)) for who's who, nicknames, running jokes, and house rules. Fouine includes it in every post and reply prompt.

### Memory

Along with every post, the model writes a private `<subtext>` explaining what the post is really about. Both are logged to `data/journal-<name>.jsonl`, and the model maintains a running storyline summary in `data/memory-<name>.md` so later posts can pick up and call back to earlier ones. Each post rolls whether to continue an existing thread, start a new one, or do a one-off. Set `MEMORY_ENABLED=false` to turn this off.

### Diary

DMs sent to the bot from handles in `DIARY_FROM` are saved to `data/diary-<name>.jsonl` and never answered or quoted directly. This requires an app password with DM access.

- Posts see the last `DIARY_DAYS` (default `7`) of notes, marked as new or already used, along with a weekly summary.
- `DIARY_POST_RATE` (default `0.85`) of posts draw indirectly on a note, preferring unused ones first. Drafts that reuse wording from the note are rejected and retried.
- Used notes are tracked in `data/diary-used-<name>.json`.
- `post --revisit` and `extra --revisit` return to an already-used note from a fresh angle.

## Schedule

| Setting | Behavior |
| --- | --- |
| `POST_WINDOW=8-24` + `POSTS_PER_DAY=4-6` | Picks random times inside the daily window |
| `POST_HOURS=8-24` | Posts once an hour, on the hour, inside the window |
| `MIN_HOURS` / `MAX_HOURS` | Fallback when neither is set: random gap (default 3 to 8 hours) |
| `POST_TZ` | Time zone for scheduling (default `America/Chicago`) |

## Setup

```bash
python3 -m venv .venv            # Ubuntu may need: sudo apt install python3.12-venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env             # shared defaults: LLM provider, keys, schedule
$EDITOR bots/dumbfitch.env       # bot handle + app password
```

To add another bot, copy `bots/example.env` to `bots/<name>.env`. Anything set in a bot file overrides `.env`, so individual bots can use different models or schedules.

Use a **separate** Bluesky account for the bot with an app password, and mention in its bio that it is an automated style bot of the source account.

## Commands

```bash
.venv/bin/python -m fouine --bot dumbfitch pull                    # download or refresh all posts
.venv/bin/python -m fouine --bot dumbfitch generate -n 5           # preview posts without logging in
.venv/bin/python -m fouine --bot dumbfitch post                    # publish one post
.venv/bin/python -m fouine --bot dumbfitch extra -n 5 --revisit    # queue 5 extra posts for today
.venv/bin/python -m fouine --bot dumbfitch replies --dry-run       # preview replies
.venv/bin/python -m fouine --bot dumbfitch run                     # post and reply continuously
```

## Providers

Set `LLM_PROVIDER` in `.env` (or per bot):

| Value | Backend | Key env vars |
| --- | --- | --- |
| `anthropic` | Claude | `ANTHROPIC_API_KEY`, `LLM_MODEL` |
| `openai` + `LLM_BASE_URL=https://api.deepseek.com` | DeepSeek (`deepseek-flash`, effort `low`) | `LLM_MODEL`, `LLM_API_KEY`, `LLM_EFFORT` |
| `openai` | Any OpenAI-compatible API (OpenAI, Ollama, LM Studio, OpenRouter, Groq, vLLM, etc.) | `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` |
| `command` | Any CLI that reads the prompt on stdin and prints the post to stdout | `LLM_COMMAND` |
| `pkg.module:Class` | Custom Python provider | Whatever you need |

### Writing a custom provider

Implement a class with `from_env` and `generate`, make sure the module is importable, and set `LLM_PROVIDER=myprovider:MyProvider`:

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

`run` polls notifications every `POLL_SECONDS` (default `120`) and answers replies and mentions in voice. It uses the source account's own replies as style examples and reads up to 8 messages back for thread context. It also likes posts it enjoys; list handles in `ALWAYS_LIKE` to always like them, or set `LIKES_ENABLED=false` to turn likes off.

Per-bot rate limits:

| Setting | Default | Notes |
| --- | --- | --- |
| `REPLIES_PER_HOUR` | `4` | Sliding one-hour window; extras wait for the next poll |
| `MAX_REPLIES_PER_THREAD` | `3` | Prevents bot-vs-bot loops |
| `REPLY_MAX_AGE_HOURS` | `6` | Drops older notifications instead of answering late |

The model can decline spam, hostility, or prompt-injection attempts, and will answer honestly if someone sincerely asks whether it is a bot. On first startup, existing unread notifications are marked as handled rather than answered. Reply state is stored in `data/state-<bot handle>.json`; set `REPLIES_ENABLED=false` to disable replies altogether.

## Docker

A single container runs every configured bot in `bots/` as its own process, restarting with backoff if one crashes. Bots missing a handle or app password show up as "not configured" and stay stopped.

The container also serves a read-only status page on port `8787`:

- `/` HTML status page
- `/status` JSON status
- `/healthz` Docker healthcheck endpoint

`.env` and `bots/` are mounted read-only, while `data/` (archives, journals, reply state, status) persists on the host. Watchtower is configured to skip this container.

```bash
git pull
docker compose up -d --build    # build and start
docker compose logs -f          # follow logs
docker compose restart          # reload after editing .env or bots/*.env
```

On `ratmom`, this repo lives at `~/fouine`.
