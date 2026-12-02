"""Download messages from the public web preview of the channel (t.me/s/<channel>).

The preview returns ~20 messages per page. Paging:
  ?before=<id>  -> messages older than <id>
  (no param)    -> the newest messages
Only the standard library is used so the GitHub Action needs no installs.
"""
from __future__ import annotations

import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

from . import config


@dataclass
class Message:
    message_id: int
    datetime_utc: str   # ISO 8601, e.g. 2026-12-02T06:55:12+00:00
    text: str


class _PreviewParser(HTMLParser):
    """Extracts (id, datetime, text) for every message on a t.me/s page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.messages: list[Message] = []
        self._cur_id: int | None = None
        self._cur_dt: str | None = None
        self._text_parts: list[str] = []
        self._text_depth = 0          # >0 while inside the message-text div
        self._in_date_link = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div" and "data-post" in a and "tgme_widget_message" in cls:
            self._flush()
            try:
                self._cur_id = int(a["data-post"].rsplit("/", 1)[1])
            except (ValueError, IndexError):
                self._cur_id = None
            self._cur_dt, self._text_parts = None, []
            return
        if self._text_depth:
            if tag == "div":
                self._text_depth += 1
            elif tag == "br":
                self._text_parts.append("\n")
            return
        if tag == "div" and "tgme_widget_message_text" in cls.split():
            self._text_depth = 1
            self._text_parts = []
        elif tag == "a" and "tgme_widget_message_date" in cls:
            self._in_date_link = True
        elif tag == "time" and self._in_date_link and "datetime" in a:
            self._cur_dt = a["datetime"]

    def handle_endtag(self, tag):
        if self._text_depth and tag == "div":
            self._text_depth -= 1
        elif tag == "a":
            self._in_date_link = False

    def handle_data(self, data):
        if self._text_depth:
            self._text_parts.append(data)

    def _flush(self):
        if self._cur_id is not None and self._cur_dt:
            text = "".join(self._text_parts).strip()
            self.messages.append(Message(self._cur_id, self._cur_dt, text))
        self._cur_id, self._cur_dt, self._text_parts = None, None, []

    def close(self):
        super().close()
        self._flush()


def parse_page(html: str) -> list[Message]:
    p = _PreviewParser()
    p.feed(html)
    p.close()
    # de-duplicate (album posts can repeat ids) and sort
    uniq = {m.message_id: m for m in p.messages}
    return [uniq[k] for k in sorted(uniq)]


def fetch_page(before: int | None = None) -> str:
    url = config.PREVIEW_URL + (f"?before={before}" if before else "")
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    delay = 5.0
    for attempt in range(config.MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            retry_after = None
            if code == 429 and hasattr(e, "headers"):
                ra = e.headers.get("Retry-After")
                retry_after = float(ra) if ra and re.fullmatch(r"\d+", ra) else None
            wait = retry_after or delay
            print(f"  fetch failed ({e}); retry {attempt + 1} in {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)
            delay *= 2
    raise RuntimeError(f"Giving up on {url}")


def scrape_newer_than(last_id: int, max_pages: int = 2000) -> list[Message]:
    """Walk backwards from the newest message until we reach `last_id`."""
    out: dict[int, Message] = {}
    before = None
    for _ in range(max_pages):
        msgs = parse_page(fetch_page(before))
        if not msgs:
            break
        for m in msgs:
            if m.message_id > last_id:
                out[m.message_id] = m
        oldest = msgs[0].message_id
        if oldest <= last_id + 1:
            break
        before = oldest
        time.sleep(config.REQUEST_DELAY_S)
    else:
        print(f"WARNING: stopped after {max_pages} pages before reaching id {last_id}", file=sys.stderr)
    return [out[k] for k in sorted(out)]


def scrape_older_than(first_id: int, pages: int, stop_before_utc: str | None = None) -> list[Message]:
    """Backfill: walk backwards from `first_id` for at most `pages` pages."""
    out: dict[int, Message] = {}
    before = first_id
    for i in range(pages):
        msgs = parse_page(fetch_page(before))
        if not msgs:
            print("Reached the beginning of the channel.")
            break
        for m in msgs:
            if m.message_id < first_id:
                out[m.message_id] = m
        before = msgs[0].message_id
        if stop_before_utc and msgs[0].datetime_utc < stop_before_utc:
            break
        if i % 50 == 0:
            print(f"  page {i}: reached id {before} ({msgs[0].datetime_utc})")
        time.sleep(config.REQUEST_DELAY_S)
    return [out[k] for k in sorted(out)]
