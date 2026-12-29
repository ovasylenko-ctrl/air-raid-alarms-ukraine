import unittest
from datetime import datetime, timezone

import build


def alarm(start, end, raion="A raion", level="raion", oblast="Kyivska oblast"):
    parse = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    return {"oblast": oblast, "raion": raion, "level": level, "start": parse(start), "end": parse(end),
            "started_at": start, "finished_at": end}


# Quiet filler alarms in another raion that keep the calendar free of gaps.
FILLER = [alarm(f"2026-01-{d:02}T10:00", f"2026-01-{d:02}T10:01", "Z raion", oblast="Sumska oblast")
          for d in range(1, 20)]


def result(*alarms, raion="A raion", **kwargs):
    table, _, _ = build.build(FILLER + list(alarms), **kwargs)
    return {row[2]: row[3:] for row in table if row[1] == raion}


class BuildTest(unittest.TestCase):
    # Kyiv is UTC+2 in January.
    def test_break_is_subtracted_from_school_window_only(self):
        r = result(alarm("2026-01-05T05:00", "2026-01-05T17:00"))  # 07:00-19:00 local
        self.assertEqual(r["2026-01-05"], [60, 480, 60, 1])

    def test_never_negative(self):
        r = result(alarm("2026-01-05T08:00", "2026-01-05T09:30"))
        self.assertEqual(r["2026-01-05"], [0, 0, 0, 1])

    def test_break_applies_to_the_day_total(self):
        r = result(alarm("2026-01-05T07:00", "2026-01-05T08:30"),
                   alarm("2026-01-05T10:00", "2026-01-05T11:30"))
        self.assertEqual(r["2026-01-05"], [0, 60, 0, 2])

    def test_split_at_local_midnight(self):
        r = result(alarm("2026-01-05T21:00", "2026-01-05T23:00"))  # 23:00-01:00 local
        self.assertEqual(r["2026-01-05"], [0, 0, 60, 1])
        self.assertEqual(r["2026-01-06"], [60, 0, 0, 1])

    def test_oblast_alarm_overlapping_raion_alarm_counts_once(self):
        r = result(alarm("2026-01-05T00:00", "2026-01-05T01:00"),
                   alarm("2026-01-05T00:30", "2026-01-05T02:00", "", "oblast"))
        self.assertEqual(r["2026-01-05"], [120, 0, 0, 1])

    def test_hromada_alarm_is_optional(self):
        rows = [alarm("2026-01-04T00:00", "2026-01-04T01:00"),
                alarm("2026-01-05T00:00", "2026-01-05T01:00", level="hromada")]
        self.assertEqual(result(*rows)["2026-01-05"], [0, 0, 0, 0])
        self.assertEqual(result(*rows, include_hromada=True)["2026-01-05"], [60, 0, 0, 1])

    def test_unrecorded_end_leaves_days_out(self):
        r = result(alarm("2026-01-05T00:00", "2026-01-08T00:00"))
        self.assertIn("2026-01-04", r)
        self.assertNotIn("2026-01-06", r)
        self.assertIn("2026-01-09", r)

    def test_source_gap_leaves_days_out(self):
        rows = [r for r in FILLER if not 5 <= r["start"].day <= 8]
        days = {row[2] for row in build.build(rows)[0]}
        self.assertIn("2026-01-03", days)
        self.assertFalse(days & {f"2026-01-0{d}" for d in range(4, 10)})

    def test_clock_change_day(self):
        a, b = build.day_edges(datetime(2026, 3, 29).date())[0]
        self.assertEqual((b - a).total_seconds(), 7 * 3600)


if __name__ == "__main__":
    unittest.main()
