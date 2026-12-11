"""Unit tests for Fouine's core prompt, memory, diary, and scheduling logic."""

from __future__ import annotations

import os
import random
import sys
import types
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

# Allow running unit tests without optional runtime deps installed.
for _mod_name in ("atproto", "dotenv"):
    if _mod_name not in sys.modules:
        try:
            __import__(_mod_name)
        except ModuleNotFoundError:
            _stub = types.ModuleType(_mod_name)
            for _attr in ("CAR", "Client", "IdResolver", "models", "load_dotenv"):
                setattr(_stub, _attr, MagicMock())
            sys.modules[_mod_name] = _stub

from fouine import diary, memory, prompt
from fouine.__main__ import next_in_window, next_scheduled
from fouine.archive import Post


class TestPromptClean(unittest.TestCase):
    def test_extracts_post_and_strips_think(self):
        raw = "<think>hmm what to say</think>\n<subtext>secret</subtext>\n<post>hello world</post>"
        post, reason = prompt.clean(raw, set())
        self.assertEqual(post, "hello world")
        self.assertEqual(reason, "ok")

    def test_unwraps_single_surrounding_quotes(self):
        post, reason = prompt.clean('<post>"just a thought"</post>', set())
        self.assertEqual(post, "just a thought")
        self.assertEqual(reason, "ok")

    def test_preserves_internal_quotes(self):
        post, reason = prompt.clean('<post>"a" and "b"</post>', set())
        self.assertEqual(post, '"a" and "b"')
        self.assertEqual(reason, "ok")

    def test_strips_at_mentions(self):
        post, reason = prompt.clean("<post>hey @alice.bsky.social and @bob!</post>", set())
        self.assertEqual(post, "hey alice.bsky.social and bob!")
        self.assertEqual(reason, "ok")

    def test_rejects_over_300_chars(self):
        post, reason = prompt.clean(f"<post>{'a' * 301}</post>", set())
        self.assertIsNone(post)
        self.assertIn("too long", reason)

    def test_rejects_verbatim_copy(self):
        post, reason = prompt.clean("<post>Already Said This</post>", {"already said this"})
        self.assertIsNone(post)
        self.assertIn("verbatim", reason)

    def test_rejects_banned_text(self):
        with patch.dict(os.environ, {"BANNED_TEXT": "spoiler|secret"}):
            post, reason = prompt.clean("<post>huge spoiler ahead</post>", set())
            self.assertIsNone(post)
            self.assertIn("banned", reason)


class TestTopicsAndKaomoji(unittest.TestCase):
    def test_configured_topics_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BOT_TOPICS", None)
            self.assertEqual(prompt.configured_topics(), prompt.TOPICS)

    def test_configured_topics_custom_weights(self):
        with patch.dict(os.environ, {"BOT_TOPICS": "2:games|1:music|books"}):
            topics = prompt.configured_topics()
            self.assertEqual(len(topics), 3)
            self.assertAlmostEqual(sum(w for w, _ in topics), 1.0)
            self.assertEqual([t for _, t in topics], ["games", "music", "books"])

    def test_pick_direction_uses_topics(self):
        with patch.dict(os.environ, {"BOT_TOPICS": "1:custom-topic-xyz"}):
            rng = random.Random(1)
            # Run several rolls; at least one should be a new thread or one-off with our topic
            directions = [prompt.pick_direction(rng) for _ in range(20)]
            self.assertTrue(any("custom-topic-xyz" in d for d in directions))

    def test_kaomoji_detection_and_hint(self):
        posts = [
            Post(cid="1", created_at="2026-01-01", text="yay (◕‿◕)", is_reply=False, is_quote=False, has_media=False, langs=["en"]),
            Post(cid="2", created_at="2026-01-02", text="hmm (｡•́︿•̀｡)", is_reply=False, is_quote=False, has_media=False, langs=["en"]),
            Post(cid="3", created_at="2026-01-03", text="plain (ascii)", is_reply=False, is_quote=False, has_media=False, langs=["en"]),
        ]
        self.assertEqual(prompt.kaomojis(posts[0].text), ["(◕‿◕)"])
        self.assertEqual(prompt.kaomojis(posts[2].text), [])
        hint = prompt.kaomoji_hint(posts, ["yay (◕‿◕)"])
        self.assertIn("(◕‿◕)", hint)
        self.assertIn("(｡•́︿•̀｡)", hint)


class TestMemoryAndDiary(unittest.TestCase):
    def test_extract_subtext(self):
        raw = "<subtext> feeling tired after work </subtext><post>hi</post>"
        self.assertEqual(memory.extract_subtext(raw), "feeling tired after work")

    def test_too_similar_opener(self):
        reason = memory.too_similar("why does everyone keep doing this", ["why does everyone love coffee"])
        self.assertIsNotNone(reason)
        self.assertIn("same opening", reason)

    def test_too_similar_jaccard(self):
        reason = memory.too_similar("making spicy noodles tonight", ["tonight making spicy noodles again"])
        self.assertIsNotNone(reason)

    def test_not_too_similar(self):
        self.assertIsNone(memory.too_similar("just finished a great movie", ["the train was late today"]))

    def test_diary_too_literal_and_stopwords(self):
        notes = ["birch annoyed me about the dentist appointment"]
        self.assertIsNotNone(diary.too_literal("birch and the dentist again", notes))
        with patch.dict(os.environ, {"DIARY_STOPWORDS": "birch, dentist"}):
            self.assertIsNone(diary.too_literal("birch and the dentist again", notes))

    def test_note_ids_from(self):
        raw = "<subtext>x</subtext><from_note>msg123</from_note><post>hi</post>"
        self.assertEqual(diary.note_ids_from(raw), ["msg123"])


class TestScheduling(unittest.TestCase):
    def test_next_scheduled_wraps_to_window(self):
        tz = "America/Chicago"
        # 2:30 AM local -> next allowed hour in 8-24 is 8:00 AM same day
        start = datetime(2026, 6, 15, 2, 30, tzinfo=ZoneInfo(tz)).timestamp()
        nxt = datetime.fromtimestamp(next_scheduled(start, "8-24", tz), ZoneInfo(tz))
        self.assertEqual((nxt.hour, nxt.minute), (8, 0))

    def test_next_in_window_stays_inside_window(self):
        tz = "America/Chicago"
        start = datetime(2026, 6, 15, 10, 0, tzinfo=ZoneInfo(tz)).timestamp()
        for _ in range(25):
            ts = next_in_window(start, "8-24", "4-6", tz)
            self.assertGreater(ts, start)
            dt = datetime.fromtimestamp(ts, ZoneInfo(tz))
            self.assertGreaterEqual(dt.hour, 8)


if __name__ == "__main__":
    unittest.main()
