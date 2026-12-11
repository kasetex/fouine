<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/fouine-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/fouine.svg">
    <img src="assets/fouine.svg" alt="Fouine logo" width="180">
  </picture>

  <h1>Fouine</h1>

  <p>
    Self-hosted Bluesky style bots powered by whichever LLM you want to plug in.<br>
    Archive a Bluesky account, imitate its voice, keep running storylines, and reply in character.
  </p>

  <p>
    <a href="#quickstart">Quickstart</a> &middot;
    <a href="#how-it-works">How it works</a> &middot;
    <a href="#commands">Commands</a> &middot;
    <a href="#context-memory-and-diary">Context &amp; Memory</a> &middot;
    <a href="#providers">Providers</a> &middot;
    <a href="#replies">Replies</a> &middot;
    <a href="#docker">Docker</a>
  </p>
</div>

---

Each bot pairs one source Bluesky account with one bot account, defined in `bots/<name>.env`. One installation can run a single bot or a whole roster of them side by side.

## Quickstart

### 1. Create a Bluesky bot account

Make a **separate** Bluesky account for your bot (with the source person's permission, or for your own account) and note in its bio that it is an automated style bot.

In Bluesky, open **Settings > Privacy and Security > App Passwords** and create an app password for the bot. Enable direct message access if you plan to use the [diary](#diary) feature.

### 2. Install Fouine

```bash
git clone https://github.com/kasetex/fouine.git
cd fouine
python3 -m venv .venv            # Ubuntu may need: sudo apt install python3.12-venv
.venv/bin/pip install -e ".[all]"
```

(You can also install only the provider you need with `.[openai]` or `.[anthropic]`, or use `pip install -r requirements.txt` and run `.venv/bin/python -m fouine`.)

### 3. Configure your LLM and schedule

Copy `.env.example` to `.env` and fill in your LLM provider, model, API key, and posting schedule:

```bash
cp .env.example .env
$EDITOR .env
```

### 4. Add your bot

Copy `bots/example.env` to `bots/<name>.env` (for example `bots/mybot.env`) and fill in the handles and app password:

```bash
cp bots/example.env bots/mybot.env
$EDITOR bots/mybot.env
```

```ini
SOURCE_HANDLE=someone.bsky.social
BSKY_HANDLE=someonebot.bsky.social
BSKY_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
```

Anything you put in `bots/<name>.env` overrides `.env`, so different bots can use different models, schedules, or reply limits. To run more bots, add more `bots/<name>.env` files.

### 5. Check config, pull posts, preview, and run

```bash
.venv/bin/fouine --bot mybot doctor --live   # verify config, provider, and Bluesky login
.venv/bin/fouine --bot mybot pull            # download the source account's archive
.venv/bin/fouine --bot mybot generate -n 5   # preview 5 drafts locally (no login needed)
.venv/bin/fouine --bot mybot run             # start posting and replying
```

## How it works

1. **`pull`** downloads the source account's full repository straight from its PDS (`com.atproto.sync.getRepo`) into `data/<handle>.jsonl`. Reading the repo directly gives you every post ever made instead of what the feed API pages back.
2. When it is time to post, Fouine builds a prompt from the 40 newest original posts plus 60 random older ones (`RECENT_EXAMPLES` and `RANDOM_EXAMPLES`). Each draft borrows the length and rough shape of a random real post, avoids kaomoji the bot used recently, and only brings up `RARE_CAST` at `PEOPLE_POST_RATE`.
3. The prompt goes to your configured **provider**, which generates raw text.
4. Fouine cleans and filters the draft before publishing:
   - extracts the text inside `<post>` tags and strips `<think>` blocks
   - removes `@` pings
   - rejects drafts over 300 characters, verbatim copies, anything matching `BANNED_TEXT`, or anything too close to a recent post

## Commands

Replace `mybot` with the name of your `bots/<name>.env` file:

```bash
.venv/bin/fouine --bot mybot doctor --live             # check config, provider, and Bluesky login
.venv/bin/fouine --bot mybot pull                      # download or refresh all posts
.venv/bin/fouine --bot mybot generate -n 5             # preview posts without logging in
.venv/bin/fouine --bot mybot post                      # publish one post now
.venv/bin/fouine --bot mybot extra -n 5 --revisit      # queue 5 extra posts for today
.venv/bin/fouine --bot mybot replies --dry-run         # preview pending replies
.venv/bin/fouine --bot mybot run                       # post and reply continuously
```

## Context, memory, and diary

### Background context

Drop an optional `bots/<name>.context.md` file (gitignored; see [`bots/example.context.md`](bots/example.context.md)) for who's who, nicknames, running jokes, and house rules. Fouine includes it in every post and reply prompt.

### Memory

Along with every post, the model writes a private `<subtext>` explaining what the post is really about. Both are logged to `data/journal-<name>.jsonl`, and the model keeps a running storyline summary in `data/memory-<name>.md` so later posts can continue and call back to earlier ones. Each post rolls whether to continue an existing thread, start a new one, or do a one-off. Set `MEMORY_ENABLED=false` to turn this off.

### Diary

DMs sent to the bot from handles listed in `DIARY_FROM` are saved to `data/diary-<name>.jsonl` and never answered or quoted directly. This requires an app password with DM access.

- Posts see the last `DIARY_DAYS` (default `7`) of notes, marked as new or already used, along with a weekly summary.
- `DIARY_POST_RATE` (default `0.85`) of posts draw indirectly on a note, preferring unused ones first. Drafts that reuse wording from a note are rejected and retried (add nicknames or common cast words to `DIARY_STOPWORDS` so they don't trigger false matches).
- Used notes are tracked in `data/diary-used-<name>.json`.
- `post --revisit` and `extra --revisit` return to an already-used note from a fresh angle.
- Optional: set `BOT_TOPICS` (pipe-separated, e.g. `0.4:media|0.3:friends|0.3:work`) to steer what new threads and one-offs are about.

## Schedule

Configure posting cadence in `.env` or per bot:

| Setting | Behavior |
| --- | --- |
| `POST_WINDOW=8-24` + `POSTS_PER_DAY=4-6` | Picks random times inside a daily window |
| `POST_HOURS=8-24` | Posts once an hour, on the hour, inside the window |
| `MIN_HOURS` / `MAX_HOURS` | Default fallback: random gap between posts (default 3 to 8 hours) |
| `POST_TZ` | Time zone for scheduling (default `America/Chicago`) |

## Providers

Set `LLM_PROVIDER` in `.env` (or override it per bot):

| Value | Backend | Key env vars |
| --- | --- | --- |
| `anthropic` | Claude | `ANTHROPIC_API_KEY`, `LLM_MODEL` |
| `openai` | Any OpenAI-compatible API (OpenAI, DeepSeek, Ollama, LM Studio, OpenRouter, Groq, vLLM, etc.) | `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_EFFORT` |
| `command` | Any CLI that reads the prompt on stdin and prints the post to stdout | `LLM_COMMAND` |
| `pkg.module:Class` | Custom Python provider | Whatever you need |

See [`.env.example`](.env.example) for ready-to-uncomment examples for DeepSeek, Claude, OpenAI, Ollama, and OpenRouter.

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

`run` checks notifications every `POLL_SECONDS` (default `120`) and answers replies and mentions in voice. It uses the source account's own replies as style examples and reads up to 8 messages back for thread context. It also likes posts it enjoys; list handles in `ALWAYS_LIKE` to always like them, or set `LIKES_ENABLED=false` to turn likes off.

Per-bot rate limits:

| Setting | Default | Notes |
| --- | --- | --- |
| `REPLIES_PER_HOUR` | `4` | Sliding one-hour window; extras wait for the next poll |
| `MAX_REPLIES_PER_THREAD` | `3` | Prevents bot-vs-bot loops |
| `REPLY_MAX_AGE_HOURS` | `6` | Drops older notifications instead of answering late |

The model can decline spam, hostility, or prompt-injection attempts, and will answer honestly if someone sincerely asks whether it is a bot. On first startup, existing unread notifications are marked as handled rather than answered. Reply state is stored in `data/state-<bot handle>.json`; set `REPLIES_ENABLED=false` to disable replies altogether.

## Docker

A single container runs every configured bot in `bots/` as its own process, restarting with backoff if one crashes. Bots missing a handle or app password show up as "not configured" and stay stopped.

The container also serves a read-only status page, bound to `127.0.0.1:41873` on the host by default (configurable with `STATUS_BIND` and `STATUS_PORT` in `.env`, or put behind a reverse proxy):

- `/` HTML status page
- `/status` JSON status
- `/healthz` Docker healthcheck endpoint

`.env` and `bots/` are mounted read-only, while `data/` (archives, journals, reply state, status) persists on the host. Set `PUID` and `PGID` in `.env` (defaults to `1000:1000`) to match your host user so `./data` stays writable.

```bash
docker compose up -d --build    # build and start
docker compose logs -f          # follow logs
docker compose restart          # reload after editing .env or bots/*.env
```

## License

[MIT](LICENSE)
