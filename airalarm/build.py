"""Build (1) alert intervals and (2) the hourly-minutes table from the raw archive.

Everything is rebuilt from raw messages on each run. This keeps the output consistent
when an alert started yesterday and ended today, or when a backfill adds older data.

Only air alerts are used (see parse.classify); threat warnings are ignored.

Hour buckets are Kyiv local time. Kyiv's UTC offset is always a whole number of hours,
so each Kyiv hour is exactly one UTC hour. Two DST effects follow:
  * last Sunday of March: local hour 03 does not exist (column stays 0);
  * last Sunday of October: local hour 03 happens twice, so h03 can hold up to 120 minutes.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import config, parse, regions
from .scrape import Message

HOURS = [f"h{h:02d}" for h in range(24)]
PLACE_COLS = ["oblast", "raion", "hromada", "admin_level", "pcode"]


@dataclass
class Interval:
    region: str                  # hashtag seen at alert start
    place: regions.Place
    start_utc: datetime
    end_utc: datetime
    start_message_id: int
    end_message_id: int | None   # None = still open (no "Відбій" seen yet)

    @property
    def admin_level(self):
        return self.place.admin_level if self.place.admin_level is not None else ""


def _dt(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def _identity(tag: str) -> tuple:
    """Alerts are tracked per resolved place, so an old and a new raion name
    (e.g. #Новомосковський_район / #Самарівський_район) are the same series."""
    p = regions.resolve(tag)
    return p.pcode if p.mapped else ("#", parse.key(tag))


def build_intervals(messages: list[Message], data_until_utc: datetime) -> tuple[list[Interval], dict]:
    """Pair alert_start / alert_end per region with a simple state machine.

    * a start while the region is already on alert is ignored (alert continues);
    * an end with no open alert is ignored (counted in stats);
    * alerts still open at the end of the data run until `data_until_utc` and are
      marked open; the next run recomputes them once the "Відбій" arrives.
    """
    open_: dict[tuple, tuple[datetime, int, str]] = {}
    out: list[Interval] = []
    stats = defaultdict(int)
    for m in messages:
        ev = parse.to_event(m.message_id, m.datetime_utc, m.text)
        if ev.kind not in (parse.ALERT_START, parse.ALERT_END):
            stats["skipped_non_alert"] += 1
            continue
        stats[ev.kind] += 1
        if not ev.regions:
            stats["no_region"] += 1
            continue
        t = _dt(ev.datetime_utc)
        for tag in ev.regions:
            ident = _identity(tag)
            if ev.kind == parse.ALERT_START:
                if ident in open_:
                    stats["duplicate_start"] += 1
                else:
                    open_[ident] = (t, ev.message_id, tag)
            else:
                if ident not in open_:
                    stats["end_without_start"] += 1
                    continue
                st, sid, stag = open_.pop(ident)
                out.append(Interval(stag, regions.resolve(stag), st, t, sid, ev.message_id))
    for st, sid, stag in open_.values():
        out.append(Interval(stag, regions.resolve(stag), st, max(st, data_until_utc), sid, None))
        stats["open_at_end"] += 1
    out.sort(key=lambda i: (i.start_utc, i.region))
    return out, dict(stats)


def _place_key(iv: Interval) -> tuple:
    p = iv.place
    return (p.oblast, p.raion, p.hromada, iv.admin_level, p.pcode,
            "" if p.mapped else parse.key(iv.region))


def hourly_seconds(intervals: list[Interval]) -> dict[tuple, dict[int, float]]:
    """{(kyiv_date, place_key): {hour: seconds}}"""
    acc: dict[tuple, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for iv in intervals:
        pk = _place_key(iv)
        cur = iv.start_utc
        while cur < iv.end_utc:
            bucket_start = cur.replace(minute=0, second=0, microsecond=0)
            seg_end = min(bucket_start + timedelta(hours=1), iv.end_utc)
            local = bucket_start.astimezone(config.KYIV)
            acc[(local.date().isoformat(), pk)][local.hour] += (seg_end - cur).total_seconds()
            cur = seg_end
    return acc


def _write_by_year(directory, header, by_year):
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("*.csv"):
        if old.stem not in by_year:
            old.unlink()
    for year, rows in by_year.items():
        with (directory / f"{year}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)


def write_intervals(intervals: list[Interval]) -> None:
    by_year: dict[str, list] = defaultdict(list)
    for iv in intervals:
        start = iv.start_utc.astimezone(config.KYIV)
        by_year[str(start.year)].append([
            start.date().isoformat(), iv.place.oblast, iv.place.raion, iv.place.hromada,
            iv.admin_level, iv.place.pcode, start.isoformat(), iv.end_utc.astimezone(config.KYIV).isoformat(),
            round((iv.end_utc - iv.start_utc).total_seconds() / 60, 1),
            int(iv.end_message_id is not None),
            iv.region, iv.start_message_id, iv.end_message_id or "",
        ])
    _write_by_year(config.INTERVALS_DIR,
                   ["date", *PLACE_COLS, "start_kyiv", "end_kyiv", "duration_min", "is_closed",
                    "region_tag", "start_message_id", "end_message_id"], by_year)


def write_hourly(intervals: list[Interval]) -> int:
    """data/hourly/YYYY.csv — one row per (Kyiv date, place) with any alert time.

    Columns: date, oblast, raion, hromada, admin_level, pcode, h00 … h23, total_min,
    has_open_alert, region_tag.
    admin_level: 1 = oblast, 2 = raion, 3 = hromada (the level the alert was announced for);
    raion / hromada are empty for alerts announced for a whole oblast (or raion).
    Cells are minutes of alert within that local hour (1 decimal). A missing
    (date, place) pair means 0 minutes on that day.
    """
    acc = hourly_seconds(intervals)
    open_days, tags = set(), {}
    for iv in intervals:
        pk = _place_key(iv)
        tags.setdefault(pk, iv.region)
        if iv.end_message_id is None:
            d = iv.start_utc.astimezone(config.KYIV).date()
            end_d = iv.end_utc.astimezone(config.KYIV).date()
            while d <= end_d:
                open_days.add((d.isoformat(), pk))
                d += timedelta(days=1)
    by_year: dict[str, list] = defaultdict(list)
    for (day, pk), hours in acc.items():
        total = sum(hours.values())
        if total <= 0:
            continue
        row = [day, *pk[:5]]
        row += [round(hours[h] / 60, 1) if h in hours else 0 for h in range(24)]
        row += [round(total / 60, 1), int((day, pk) in open_days), tags[pk]]
        by_year[day[:4]].append(row)
    for rows in by_year.values():
        rows.sort(key=lambda r: (r[0], r[4] or 9, r[1], r[2], r[3], r[-1]))
    _write_by_year(config.HOURLY_DIR,
                   ["date", *PLACE_COLS, *HOURS, "total_min", "has_open_alert", "region_tag"],
                   by_year)
    return sum(len(r) for r in by_year.values())


def write_unmapped(intervals: list[Interval]) -> int:
    """List hashtags that could not be matched to reference/regions.csv, with the reason."""
    agg: dict[str, list] = {}
    for iv in intervals:
        if iv.place.mapped:
            continue
        a = agg.setdefault(iv.region, [iv.admin_level, iv.start_utc, 0, iv.start_message_id, iv.place.note])
        a[2] += 1
    if not agg:
        config.UNMAPPED_FILE.unlink(missing_ok=True)
        return 0
    with config.UNMAPPED_FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["region_tag", "admin_level", "reason", "first_seen_kyiv", "alerts", "example_message"])
        for tag, (level, first, n, mid, note) in sorted(agg.items(), key=lambda x: -x[1][2]):
            w.writerow([tag, level, note, first.astimezone(config.KYIV).isoformat(), n,
                        f"https://t.me/{config.CHANNEL}/{mid}"])
    return len(agg)
