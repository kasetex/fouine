"""Pull every post an account has ever made, straight from its repo.

Uses com.atproto.sync.getRepo, which returns the whole repository as a CAR
file from the account's PDS. Public, no login needed, and unlike the feed API
it isn't capped or filtered.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from atproto import CAR, Client, IdResolver

log = logging.getLogger(__name__)


@dataclass
class Post:
    cid: str
    created_at: str
    text: str
    is_reply: bool
    is_quote: bool
    has_media: bool
    langs: list[str]


def _embed_kind(embed) -> tuple[bool, bool]:
    """Return (is_quote, has_media) for a post's embed."""
    if not isinstance(embed, dict):
        return False, False
    t = embed.get("$type", "")
    is_quote = t in ("app.bsky.embed.record", "app.bsky.embed.recordWithMedia")
    has_media = t in (
        "app.bsky.embed.images",
        "app.bsky.embed.video",
        "app.bsky.embed.recordWithMedia",
    )
    return is_quote, has_media


def pull_posts(handle_or_did: str) -> list[Post]:
    resolver = IdResolver()
    did = handle_or_did if handle_or_did.startswith("did:") else resolver.handle.resolve(handle_or_did)
    if not did:
        raise SystemExit(f"Couldn't resolve {handle_or_did}")
    pds = resolver.did.resolve(did).get_pds_endpoint()
    log.info("Downloading repo for %s (%s) from %s", handle_or_did, did, pds)

    client = Client(base_url=f"{pds}/xrpc")
    car = CAR.from_bytes(client.com.atproto.sync.get_repo({"did": did}))

    posts: list[Post] = []
    for cid, block in car.blocks.items():
        if not isinstance(block, dict) or block.get("$type") != "app.bsky.feed.post":
            continue
        is_quote, has_media = _embed_kind(block.get("embed"))
        posts.append(
            Post(
                cid=str(cid),
                created_at=block.get("createdAt", ""),
                text=block.get("text", "") or "",
                is_reply="reply" in block,
                is_quote=is_quote,
                has_media=has_media,
                langs=block.get("langs") or [],
            )
        )
    posts.sort(key=lambda p: p.created_at)
    return posts


def save(posts: list[Post], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for p in posts:
            f.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")


def load(path: Path) -> list[Post]:
    with path.open(encoding="utf-8") as f:
        return [Post(**json.loads(line)) for line in f if line.strip()]
