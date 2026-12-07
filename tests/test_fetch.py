"""Tests for fetch.py. No network: feeds are built in memory as RSS bytes."""
import io
import json
import sys
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fetch

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
DEFAULTS = {"max_items": 10, "order": "feed", "summary_word_limit": 40}
SOURCE = {"name": "Test", "url": "https://example.com/feed"}


def rss(*items: str) -> bytes:
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>{"".join(items)}</channel></rss>'.encode()


def item(title="Title", link="https://example.com/a", summary="Summary", hours_ago=1.0, dated=True):
    date = f"<pubDate>{format_datetime(NOW - timedelta(hours=hours_ago))}</pubDate>" if dated else ""
    return f"<item><title>{title}</title><link>{link}</link><description>{summary}</description>{date}</item>"


def parse(*items, source=SOURCE, defaults=DEFAULTS):
    return fetch.items_from_feed(rss(*items), source, defaults, NOW)


class TextTests(unittest.TestCase):
    def test_clean_text_strips_tags_and_decodes_entities(self):
        self.assertEqual(fetch.clean_text("<p>Hello <b>world</b> &amp; more</p>"), "Hello world & more")

    def test_clean_text_keeps_escaped_markup_as_text(self):
        self.assertEqual(fetch.clean_text("&lt;script&gt;x"), "<script>x")

    def test_clean_text_removes_control_and_bidi_characters(self):
        self.assertEqual(fetch.clean_text("a‮b\x07c​d"), "abcd")

    def test_truncate_words(self):
        self.assertEqual(fetch.truncate_words("one two three", 5), "one two three")
        self.assertEqual(fetch.truncate_words("one two three", 2), "one two…")

    def test_safe_link(self):
        self.assertEqual(fetch.safe_link(" https://x.org/a "), "https://x.org/a")
        for bad in ("javascript:alert(1)", "data:text/html,x", "/relative", "", None):
            self.assertIsNone(fetch.safe_link(bad))


class FeedTests(unittest.TestCase):
    def test_item_has_only_the_minimal_fields(self):
        (result,) = parse(item())
        self.assertEqual(set(result), {"id", "source", "title", "summary", "link", "published"})
        self.assertEqual(result["source"], "Test")
        self.assertEqual(len(result["id"]), 12)

    def test_items_older_than_24_hours_dropped(self):
        titles = [i["title"] for i in parse(item("new", hours_ago=23.9), item("old", link="https://e.com/b", hours_ago=24.1))]
        self.assertEqual(titles, ["new"])

    def test_undated_items_dropped(self):
        self.assertEqual(parse(item(dated=False)), [])

    def test_future_date_clamped_to_now(self):
        (result,) = parse(item(hours_ago=-5))
        self.assertEqual(result["published"], NOW.isoformat())

    def test_unsafe_link_or_missing_title_dropped(self):
        self.assertEqual(parse(item(link="javascript:alert(1)"), item(title="")), [])

    def test_summary_cut_to_word_limit(self):
        (result,) = parse(item(summary=" ".join(["word"] * 100)))
        self.assertEqual(len(result["summary"].split(" ")), 40)
        self.assertTrue(result["summary"].endswith("…"))

    def test_per_source_overrides(self):
        source = {**SOURCE, "max_items": 1, "order": "recent"}
        items = [item("older", link="https://e.com/1", hours_ago=5), item("newer", link="https://e.com/2", hours_ago=1)]
        self.assertEqual([i["title"] for i in parse(*items, source=source)], ["newer"])

    def test_not_a_feed_is_an_error(self):
        with self.assertRaises(ValueError):
            fetch.items_from_feed(b"<html>nope", SOURCE, DEFAULTS, NOW)


class FakeResponse:
    def __init__(self, chunks=(), delay=0):
        self.chunks, self.delay = list(chunks), delay

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read1(self, n):
        time.sleep(self.delay)
        return self.chunks.pop(0) if self.chunks else b""


class DownloadTests(unittest.TestCase):
    def fetch_with(self, response):
        opener = mock.Mock(open=mock.Mock(return_value=response))
        with mock.patch.object(fetch, "OPENER", opener):
            return fetch.fetch_bytes("https://example.com/feed")

    def test_reads_whole_body(self):
        self.assertEqual(self.fetch_with(FakeResponse([b"ab", b"cd"])), b"abcd")

    def test_size_cap(self):
        with mock.patch.object(fetch, "MAX_RESPONSE_BYTES", 3), self.assertRaises(ValueError):
            self.fetch_with(FakeResponse([b"ab", b"cd"]))

    def test_slow_server_stopped_by_total_time_limit(self):
        start = time.monotonic()
        with mock.patch.object(fetch, "FETCH_TIMEOUT_SECONDS", 0.2), self.assertRaises(TimeoutError):
            self.fetch_with(FakeResponse([b"a"] * 100, delay=0.05))
        self.assertLess(time.monotonic() - start, 1)

    def test_http_feed_refused(self):
        with self.assertRaises(ValueError):
            fetch.fetch_bytes("http://example.com/feed")

    def test_redirect_to_http_refused(self):
        handler = fetch.HttpsOnlyRedirects()
        request = urllib.request.Request("https://example.com/feed")
        with self.assertRaises(urllib.error.HTTPError):
            handler.redirect_request(request, None, 302, "Found", {}, "http://example.com/feed")
        self.assertIsNotNone(handler.redirect_request(request, None, 302, "Found", {}, "https://example.org/feed"))


class BuildTests(unittest.TestCase):
    CONFIG = {"defaults": DEFAULTS, "sources": [{"name": "Good", "url": "good"}, {"name": "Bad", "url": "bad"}]}

    def fake_fetch(self, url):
        if url == "bad":
            raise OSError("connection refused")
        return rss(item())

    def test_one_failed_feed_does_not_stop_the_others(self):
        with redirect_stderr(io.StringIO()):
            data = fetch.build(self.CONFIG, NOW, fetch=self.fake_fetch)
        self.assertEqual(data["failed"], ["Bad"])
        self.assertEqual([i["source"] for i in data["items"]], ["Good"])
        self.assertEqual(data["sources"], ["Good", "Bad"])

    def test_every_feed_failing_raises(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError):
            fetch.build(self.CONFIG, NOW, fetch=lambda url: (_ for _ in ()).throw(OSError()))

    def test_failure_details_stay_out_of_the_output(self):
        with redirect_stderr(io.StringIO()):
            data = fetch.build(self.CONFIG, NOW, fetch=self.fake_fetch)
        self.assertNotIn("refused", json.dumps(data))

    def test_empty_has_no_items(self):
        self.assertEqual(fetch.empty(NOW)["items"], [])

    def test_config_file_is_valid(self):
        config = fetch.tomllib.loads(fetch.CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertTrue(config["sources"])
        for source in config["sources"]:
            self.assertTrue(source["url"].startswith("https://"), source)
            fetch.settings_for(source, config["defaults"])


if __name__ == "__main__":
    unittest.main()
