#!/usr/bin/env python3
"""Fetch the RSS feeds in config.toml and write a small JSON file of recent headlines.

Usage: fetch.py [--out PATH] [--empty]

Only a title, a word-limited summary, the link, the source and the publish time
are kept per item, and only for items published in the last 24 hours. A feed
that fails is reported by name and skipped; the others still publish.
--empty writes a file with no items, to take the site's content down.
"""

import argparse
import hashlib
import json
import re
import signal
import sys
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import feedparser

CONFIG_PATH = Path(__file__).parent / "config.toml"

MAX_AGE = timedelta(hours=24)  # fixed: nothing older is ever written out
MAX_ENTRIES_READ = 100         # backstop before filtering
MAX_TITLE_CHARS = 300
FETCH_TIMEOUT_SECONDS = 15     # whole download, not just one socket read
MAX_RESPONSE_BYTES = 5_000_000
USER_AGENT = "headline-briefing/2.0 (personal RSS headline reader; +https://github.com/jack-hallybone/headline-briefing)"

TAG_RE = re.compile(r"<[^>]*>")
# Control characters (except tab/newline), zero-width and bidi-override marks, BOM.
UNSAFE_CHARS_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f​-‏‪-‮⁦-⁩﻿]")


def clean_text(text: str) -> str:
    """Feed HTML to one line of plain text. Entities are decoded after tags are
    removed, so escaped markup stays visible as text (the page never parses it)."""
    text = unescape(TAG_RE.sub(" ", text or ""))
    return re.sub(r"\s+", " ", UNSAFE_CHARS_RE.sub("", text)).strip()


def truncate_words(text: str, limit: int) -> str:
    words = text.split(" ")
    return text if len(words) <= limit else " ".join(words[:limit]) + "…"


def safe_link(url: str) -> str | None:
    url = (url or "").strip()
    return url if url.lower().startswith(("https://", "http://")) else None


def published_at(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if value:
            return datetime(*value[:6], tzinfo=timezone.utc)
    return None


class HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to another https address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise urllib.error.HTTPError(newurl, code, "refused redirect away from https", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(HttpsOnlyRedirects)


def _too_slow(signum, frame):
    raise TimeoutError(f"download took over {FETCH_TIMEOUT_SECONDS}s")


def fetch_bytes(url: str) -> bytes:
    """Download an https feed with a size cap and a hard limit on the whole
    request (connect, headers, every redirect and the body), so a server that
    drips data slowly can't hold the run."""
    if not url.lower().startswith("https://"):
        raise ValueError("only https feeds are fetched")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    previous = signal.signal(signal.SIGALRM, _too_slow)
    signal.setitimer(signal.ITIMER_REAL, FETCH_TIMEOUT_SECONDS)
    try:
        with OPENER.open(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            chunks, total = [], 0
            while chunk := response.read1(65536):
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise ValueError("response too large")
                chunks.append(chunk)
        return b"".join(chunks)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def settings_for(source: dict, defaults: dict) -> dict:
    return {key: source.get(key, defaults[key]) for key in ("max_items", "order", "summary_word_limit")}


def items_from_feed(raw: bytes, source: dict, defaults: dict, now: datetime) -> list[dict]:
    settings = settings_for(source, defaults)
    name = clean_text(source["name"])
    parsed = feedparser.parse(raw)
    if parsed.bozo and not parsed.entries:
        raise ValueError("not a readable feed")

    items = []
    for entry in parsed.entries[:MAX_ENTRIES_READ]:
        title = clean_text(entry.get("title", ""))[:MAX_TITLE_CHARS]
        link = safe_link(entry.get("link", ""))
        when = published_at(entry)
        # Undated items are dropped: there's no way to know they're under 24 hours old.
        if not title or not link or when is None:
            continue
        when = min(when, now)  # a future date is clamped, so it can't outlive the window
        if now - when > MAX_AGE:
            continue
        summary = clean_text(entry.get("summary", "") or entry.get("description", ""))
        items.append({
            # Hash of the link: lets the page remember what you've read without storing the URL.
            "id": hashlib.sha256(link.encode()).hexdigest()[:12],
            "source": name,
            "title": title,
            "summary": truncate_words(summary, settings["summary_word_limit"]),
            "link": link,
            "published": when.isoformat(),
        })

    if settings["order"] == "recent":
        items.sort(key=lambda item: item["published"], reverse=True)
    return items[: settings["max_items"]]


def build(config: dict, now: datetime, fetch=fetch_bytes) -> dict:
    defaults, sources = config["defaults"], config["sources"]
    items, failed = [], []
    for source in sources:
        try:
            items += items_from_feed(fetch(source["url"]), source, defaults, now)
        except Exception as exc:  # one bad feed must not stop the others
            failed.append(clean_text(source["name"]))
            print(f"  ! {source['name']}: {type(exc).__name__}: {exc}", file=sys.stderr)
    if len(failed) == len(sources):
        raise RuntimeError("every feed failed; keeping the previous deploy")
    return {
        "generated_at": now.isoformat(),
        "sources": [clean_text(s["name"]) for s in sources],  # display order
        "failed": failed,
        "items": items,
    }


def empty(now: datetime) -> dict:
    return {"generated_at": now.isoformat(), "sources": [], "failed": [], "items": []}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/data.json")
    parser.add_argument("--empty", action="store_true", help="write no items (take content down)")
    args = parser.parse_args()

    now = datetime.now(timezone.utc).replace(microsecond=0)
    if args.empty:
        data = empty(now)
    else:
        config = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        try:
            data = build(config, now)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # Counts only: Actions logs are kept, so no headline text goes in them.
    print(f"Wrote {len(data['items'])} items to {out}; {len(data['failed'])} feed(s) failed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
