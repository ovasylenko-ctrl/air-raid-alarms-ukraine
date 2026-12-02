"""Command line entry point.

  python -m airalarm update               # scrape new messages + rebuild tables (daily job)
  python -m airalarm backfill --pages 3000 [--since 2022-02-24]
  python -m airalarm build                # rebuild tables from data/raw only (no network)
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from . import build, scrape, storage


def cmd_build() -> None:
    msgs = storage.load_all()
    if not msgs:
        print("No raw data yet.")
        return
    state = storage.read_state()
    until = max(
        datetime.fromisoformat(state.get("last_scrape_utc", msgs[-1].datetime_utc)),
        datetime.fromisoformat(msgs[-1].datetime_utc),
    ).astimezone(timezone.utc)
    intervals, stats = build.build_intervals(msgs, until)
    build.write_intervals(intervals)
    rows = build.write_hourly(intervals)
    unmapped = build.write_unmapped(intervals)
    print(f"Messages: {len(msgs)}  intervals: {len(intervals)}  hourly rows: {rows}")
    print("Parse stats:", stats)
    if unmapped:
        print(f"NOTE: {unmapped} region hashtags could not be matched to reference/regions.csv "
              f"– see data/unmapped_regions.csv")
    storage.write_state(parse_stats=stats, unmapped_regions=unmapped, messages_total=len(msgs),
                        first_message_id=msgs[0].message_id, last_message_id=msgs[-1].message_id)


def cmd_update() -> None:
    rng = storage.id_range()
    # last id SEEN (threat messages are not stored, so the stored max can lag behind)
    last_id = max(storage.read_state().get("last_seen_id", 0), rng[1] if rng else 0)
    started = storage.now_utc_iso()
    if last_id == 0:
        print("Empty archive: fetching only the newest page. Run `backfill` for history.")
        new = scrape.parse_page(scrape.fetch_page())
    else:
        new = scrape.scrape_newer_than(last_id)
    added = storage.append_messages(new)
    storage.write_state(last_scrape_utc=started,
                        last_seen_id=max([last_id] + [m.message_id for m in new]))
    print(f"New messages: {added} (after id {last_id})")
    cmd_build()


def cmd_backfill(pages: int, since: str | None) -> None:
    rng = storage.id_range()
    if not rng:
        first_page = scrape.parse_page(scrape.fetch_page())
        storage.append_messages(first_page)
        storage.write_state(last_scrape_utc=storage.now_utc_iso(),
                            last_seen_id=max(m.message_id for m in first_page),
                            first_seen_id=min(m.message_id for m in first_page))
        rng = storage.id_range()
    stop = f"{since}T00:00:00" if since else None
    added, done, chunk = 0, 0, 200     # save every 200 pages so a crash loses little
    # oldest id SEEN; threat messages are not stored, so track it in state
    seen = [storage.read_state().get("first_seen_id")] + ([rng[0]] if rng else [])
    first_id = min(x for x in seen if x)
    while done < pages:
        n = min(chunk, pages - done)
        old = scrape.scrape_older_than(first_id, n, stop_before_utc=stop)
        if stop:
            old = [m for m in old if m.datetime_utc >= stop]
        if not old:
            break
        added += storage.append_messages(old)
        first_id = old[0].message_id
        storage.write_state(first_seen_id=first_id)
        done += n
        print(f"Saved; total backfilled {added}, oldest id seen {first_id} ({old[0].datetime_utc})")
    print(f"Backfill finished: {added} messages added")
    cmd_build()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="airalarm")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("update")
    sub.add_parser("build")
    b = sub.add_parser("backfill")
    b.add_argument("--pages", type=int, default=1000, help="max pages (~20 messages each) per run")
    b.add_argument("--since", help="stop at this date, YYYY-MM-DD (UTC)")
    a = p.parse_args(argv)
    if a.cmd == "update":
        cmd_update()
    elif a.cmd == "build":
        cmd_build()
    else:
        cmd_backfill(a.pages, a.since)
    return 0


if __name__ == "__main__":
    sys.exit(main())
