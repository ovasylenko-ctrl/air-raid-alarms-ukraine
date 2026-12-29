#!/usr/bin/env python3
"""Daily learning losses from air raid alarms, per raion.

Downloads the official alarms CSV and writes one row per raion and day:
Oblast, Raion, Date, Alarms_00_08, Alarms_08_18, Alarms_18_24, # of alarms

Standard library only, Python 3.9+. See README.md for the counting rules.
"""
import argparse
import csv
import io
import sys
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SOURCE_URL = (
    "https://raw.githubusercontent.com/Vadimkin/"
    "ukrainian-air-raid-sirens-dataset/refs/heads/main/datasets/official_data_en.csv"
)
OUTPUT = Path(__file__).resolve().parent / "learning_losses_raion.csv"
HEADER = ["Oblast", "Raion", "Date", "Alarms_00_08", "Alarms_08_18", "Alarms_18_24", "# of alarms"]

KYIV = ZoneInfo("Europe/Kyiv")
WINDOWS = ((0, 8), (8, 18), (18, 24))   # local hours
SCHOOL_WINDOW = 1                       # index of 08-18 in WINDOWS
BREAK_MINUTES = 120

# The source switched to pre-renaming names in November 2026.
RAION_ALIASES = {
    "Novomoskovskyi raion": "Samarivskyi raion",
    "Novohrad-Volynskyi raion": "Zviahelskyi raion",
}
# The city has no raions in the source, so it is reported as one unit.
CITY_AS_RAION = "Kyiv City"

# No alarm starting anywhere in the country for this long means missing data.
GAP = timedelta(hours=48)
# Outside these oblasts a raion alarm this long means its end was not recorded.
STUCK = timedelta(hours=24)
LONG_ALARM_OBLASTS = {
    "Chernihivska oblast", "Dnipropetrovska oblast", "Donetska oblast", "Kharkivska oblast",
    "Khersonska oblast", "Sumska oblast", "Zaporizka oblast",
}


def read_source(location):
    if location.startswith(("http://", "https://")):
        with urllib.request.urlopen(location, timeout=120) as response:
            text = response.read().decode("utf-8-sig")
    else:
        text = Path(location).read_text(encoding="utf-8-sig")
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        row["start"] = datetime.fromisoformat(row["started_at"]).astimezone(timezone.utc)
        row["end"] = datetime.fromisoformat(row["finished_at"]).astimezone(timezone.utc)
        row["raion"] = RAION_ALIASES.get(row["raion"], row["raion"])
        rows.append(row)
    if not rows:
        raise SystemExit("The source file has no alarms")
    return rows


def local_date(moment):
    return moment.astimezone(KYIV).date()


def days_between(first, last):
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def find_gap_days(rows):
    """Local days touched by a nationwide hole in the source."""
    starts = sorted(row["start"] for row in rows)
    gaps = set()
    for before, after in zip(starts, starts[1:]):
        if after - before > GAP:
            gaps.update(days_between(local_date(before), local_date(after)))
    return gaps


def merge(intervals):
    """Join overlapping or touching intervals so no minute is counted twice."""
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def day_edges(day):
    """UTC start and end of each window; correct on clock-change days."""
    midnight = datetime.combine(day, time())

    def at(hour):
        return (midnight + timedelta(hours=hour)).replace(tzinfo=KYIV).astimezone(timezone.utc)

    return [(at(a), at(b)) for a, b in WINDOWS]


def collect(rows, include_hromada=False):
    """Alarm intervals per (oblast, raion), and raion-days with an unrecorded end."""
    raions = defaultdict(set)
    for row in rows:
        if row["raion"]:
            raions[row["oblast"]].add(row["raion"])
        elif row["oblast"] == CITY_AS_RAION:
            raions[CITY_AS_RAION].add(CITY_AS_RAION)

    intervals = defaultdict(list)
    stuck = {}
    for row in rows:
        oblast, level = row["oblast"], row["level"]
        if level == "hromada" and not include_hromada:
            continue
        targets = raions[oblast] if level == "oblast" else {row["raion"]}
        if (level == "raion" and row["end"] - row["start"] > STUCK
                and oblast not in LONG_ALARM_OBLASTS):
            for day in days_between(local_date(row["start"]), local_date(row["end"])):
                stuck[(oblast, row["raion"], day)] = row
            continue
        for raion in targets:
            intervals[(oblast, raion)].append((row["start"], row["end"]))
    units = [(oblast, raion) for oblast in raions for raion in raions[oblast]]
    return units, intervals, stuck


def build(rows, include_hromada=False):
    # The first and the last day in the source are incomplete.
    first = local_date(min(row["start"] for row in rows)) + timedelta(days=1)
    last = local_date(max(row["start"] for row in rows)) - timedelta(days=1)
    gap_days = find_gap_days(rows)
    units, intervals, stuck = collect(rows, include_hromada)
    days = [day for day in days_between(first, last) if day not in gap_days]
    edges = {day: day_edges(day) for day in days}

    seconds = defaultdict(lambda: [0.0, 0.0, 0.0])
    counts = defaultdict(int)
    for unit in units:
        for start, end in merge(intervals[unit]):
            # An alarm ending exactly at midnight does not belong to the next day.
            final = local_date(max(start, end - timedelta(microseconds=1)))
            for day in days_between(local_date(start), final):
                if day not in edges:
                    continue
                counts[(unit, day)] += 1
                for i, (a, b) in enumerate(edges[day]):
                    seconds[(unit, day)][i] += max(0.0, (min(end, b) - max(start, a)).total_seconds())

    table = []
    for day in days:
        for unit in sorted(units):
            if (*unit, day) in stuck:
                continue
            minutes = [value / 60 for value in seconds.get((unit, day), (0, 0, 0))]
            minutes[SCHOOL_WINDOW] = max(0, minutes[SCHOOL_WINDOW] - BREAK_MINUTES)
            table.append([*unit, day.isoformat(), *(round(m) for m in minutes),
                          counts.get((unit, day), 0)])
    return table, gap_days, stuck


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=SOURCE_URL, help="URL or path of the alarms CSV")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--since", type=date.fromisoformat, help="first date to write")
    parser.add_argument("--include-hromada", action="store_true",
                        help="count an alarm in a single hromada for its whole raion")
    args = parser.parse_args()

    table, gap_days, stuck = build(read_source(args.source), args.include_hromada)
    if args.since:
        table = [row for row in table if row[2] >= args.since.isoformat()]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(table)
    print(f"{len(table)} rows -> {args.output}", file=sys.stderr)
    print(f"Days left out, missing in the source: {len(gap_days)}", file=sys.stderr)
    print(f"Raion-days left out, alarm end not recorded: "
          f"{sum(1 for key in stuck if key[2] not in gap_days)}", file=sys.stderr)
    for row in {id(r): r for r in stuck.values()}.values():
        print(f"  {row['oblast']}, {row['raion']}: {row['started_at']} - {row['finished_at']}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
