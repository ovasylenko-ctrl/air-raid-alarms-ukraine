import unittest
from datetime import datetime, timezone
from pathlib import Path

from airalarm import build, parse, regions
from airalarm.scrape import Message, parse_page

FIX = Path(__file__).parent / "fixtures"


def M(i, iso, text):
    return Message(i, iso, text)


class TestScrape(unittest.TestCase):
    def test_parse_page(self):
        msgs = parse_page((FIX / "preview_page.html").read_text(encoding="utf-8"))
        self.assertEqual([m.message_id for m in msgs], [100, 101, 102])
        self.assertEqual(msgs[0].datetime_utc, "2026-11-30T21:40:00+00:00")
        self.assertIn("#Сумський_район", msgs[0].text)
        self.assertTrue(msgs[0].text.startswith("🔴"))


class TestParse(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(parse.classify("🔴 08:57 Повітряна тривога в Сумський район"), parse.ALERT_START)
        self.assertEqual(parse.classify("🟢 08:38 Відбій тривоги в Кам’янський район."), parse.ALERT_END)
        self.assertEqual(parse.classify("🟠 08:50 Загроза ударних БпЛА"), parse.THREAT_START)
        self.assertEqual(parse.classify("🔴🔴 08:38 Загроза ударних БпЛА в м. Запоріжжя!"), parse.THREAT_START)
        # threat headline that mentions an alert lower down must still be a threat
        self.assertFalse(parse.is_air_alert("🟠 Загроза БпЛА\nПовітряна тривога в Х"))
        self.assertFalse(parse.is_air_alert("🟢 Відбій загрози ударних БпЛА"))
        self.assertTrue(parse.is_air_alert("🔴 Повітряна тривога в Київська область\n#Київська_область"))

    def test_regions_multi(self):
        t = "🔴 08:54 Повітряна тривога в • Кальміуський район • Краматорський район\n#Кальміуський_район #Краматорський_район"
        self.assertEqual(parse.regions(t), ["Кальміуський_район", "Краматорський_район"])

    def test_regions_fallback_without_hashtag(self):
        self.assertEqual(parse.regions("🔴 Повітряна тривога в Кам’янський район"), ["Камянський_район"])

    def test_levels(self):
        self.assertEqual(parse.region_level("Київська_область"), "oblast")
        self.assertEqual(parse.region_level("Сумський_район"), "raion")
        self.assertEqual(parse.region_level("м_Харків_та_Харківська_територіальна_громада"), "hromada")
        self.assertEqual(parse.region_level("м_Київ"), "city")


class TestRegions(unittest.TestCase):
    def test_raion_level_2(self):
        p = regions.resolve("Камянський_район")
        self.assertEqual((p.oblast, p.raion, p.hromada, p.admin_level),
                         ("Дніпропетровська область", "Кам'янський район", "", 2))
        self.assertTrue(p.pcode.startswith("UA12"))
        self.assertEqual(regions.resolve("Могилів_Подільський_район").oblast, "Вінницька область")

    def test_renamed_raion_uses_current_name(self):
        self.assertEqual(regions.resolve("Новомосковський_район").raion, "Самарівський район")
        self.assertEqual(regions.resolve("Сєвєродонецький_район").raion, "Сіверськодонецький район")

    def test_oblast_level_1(self):
        p = regions.resolve("Київська_область")
        self.assertEqual((p.oblast, p.raion, p.hromada, p.admin_level, p.pcode),
                         ("Київська область", "", "", 1, "UA32"))
        self.assertEqual(regions.resolve("м_Київ").pcode, "UA80")
        self.assertEqual(regions.resolve("Автономна_Республіка_Крим").pcode, "UA01")

    def test_hromada_level_3_with_city(self):
        p = regions.resolve("м_Запоріжжя_та_Запорізька_територіальна_громада")
        self.assertEqual((p.oblast, p.raion, p.admin_level), ("Запорізька область", "Запорізький район", 3))
        self.assertEqual(p.hromada, "Запорізька територіальна громада")
        self.assertEqual(regions.resolve("м_Марганець_та_Марганецька_територіальна_громада").raion,
                         "Нікопольський район")

    def test_ambiguous_hromada_resolved_by_city(self):
        # "Криворізька" exists in Dnipropetrovska and Donetska oblasts
        p = regions.resolve("м_Кривий_Ріг_та_Криворізька_територіальна_громада")
        self.assertEqual(p.oblast, "Дніпропетровська область")

    def test_ambiguous_hromada_resolved_by_major_centre(self):
        # nine "Миколаївська" hromadas; only one has an oblast/raion centre (Mykolaiv)
        self.assertEqual(regions.resolve("Миколаївська_територіальна_громада").oblast, "Миколаївська область")

    def test_unresolvable_hromada_kept_unmapped(self):
        p = regions.resolve("Тестова_територіальна_громада")
        self.assertFalse(p.mapped)
        self.assertEqual((p.hromada, p.admin_level, p.pcode), ("Тестова територіальна громада", 3, ""))
        self.assertIn("not in COD-AB", p.note)

    def test_lookup_counts(self):
        import csv
        rows = list(csv.DictReader(open(regions.config.REGIONS_FILE, encoding="utf-8")))
        n = {lvl: sum(r["admin_level"] == lvl for r in rows) for lvl in "123"}
        self.assertEqual((n["1"], n["3"]), (27, 1769))


class TestBuild(unittest.TestCase):
    def _hourly(self, msgs, until):
        ivs, stats = build.build_intervals(msgs, datetime.fromisoformat(until))
        raw = build.hourly_seconds(ivs)
        acc = {}
        for (day, pk), hours in raw.items():     # re-key by the hashtag for readable asserts
            tag = next(iv.region for iv in ivs if build._place_key(iv) == pk)
            acc[(day, tag)] = hours
        return ivs, stats, acc

    def test_threats_ignored(self):
        msgs = [M(1, "2026-06-01T07:00:00+00:00", "🔴🔴 Загроза ударних БпЛА\n#Сумський_район"),
                M(2, "2026-06-01T08:00:00+00:00", "🟢 Відбій загрози\n#Сумський_район")]
        ivs, stats, _ = self._hourly(msgs, "2026-06-01T09:00:00+00:00")
        self.assertEqual(ivs, [])
        self.assertEqual(stats["skipped_non_alert"], 2)

    def test_renamed_raion_pairs_across_names(self):
        msgs = [M(1, "2024-06-01T07:00:00+00:00", "🔴 Повітряна тривога\n#Новомосковський_район"),
                M(2, "2024-06-01T07:30:00+00:00", "🟢 Відбій тривоги\n#Самарівський_район")]
        ivs, _, _ = self._hourly(msgs, "2024-06-01T09:00:00+00:00")
        self.assertEqual(len(ivs), 1)
        self.assertIsNotNone(ivs[0].end_message_id)

    def test_crosses_midnight_kyiv(self):
        # 23:40 -> 00:25 Kyiv (UTC+2 in winter)
        msgs = [M(1, "2026-11-30T21:40:00+00:00", "🔴 Повітряна тривога\n#Сумський_район"),
                M(2, "2026-11-30T22:25:00+00:00", "🟢 Відбій тривоги\n#Сумський_район")]
        ivs, _, acc = self._hourly(msgs, "2026-12-01T00:00:00+00:00")
        self.assertEqual(len(ivs), 1)
        self.assertAlmostEqual(acc[("2026-11-30", "Сумський_район")][23] / 60, 20)
        self.assertAlmostEqual(acc[("2026-12-01", "Сумський_район")][0] / 60, 25)

    def test_multi_region_and_duplicate_start(self):
        msgs = [M(1, "2026-06-01T07:00:00+00:00", "🔴 ...\n#A_район #B_район"),
                M(2, "2026-06-01T07:10:00+00:00", "🔴 ...\n#A_район"),          # duplicate
                M(3, "2026-06-01T07:30:00+00:00", "🟢 Відбій тривоги\n#A_район"),
                M(4, "2026-06-01T08:30:00+00:00", "🟢 Відбій тривоги\n#B_район")]
        msgs[0].text = "🔴 Повітряна тривога\n#A_район #B_район"
        msgs[1].text = "🔴 Повітряна тривога\n#A_район"
        ivs, stats, acc = self._hourly(msgs, "2026-06-01T09:00:00+00:00")
        self.assertEqual(stats["duplicate_start"], 1)
        # Kyiv summer = UTC+3 -> 10:00..10:30 and 10:00..11:30
        self.assertAlmostEqual(acc[("2026-06-01", "A_район")][10] / 60, 30)
        self.assertAlmostEqual(acc[("2026-06-01", "B_район")][10] / 60, 60)
        self.assertAlmostEqual(acc[("2026-06-01", "B_район")][11] / 60, 30)

    def test_open_alert_runs_to_data_end(self):
        msgs = [M(1, "2026-12-02T08:00:00+00:00", "🔴 Повітряна тривога\n#Луганська_область")]
        ivs, stats, acc = self._hourly(msgs, "2026-12-02T09:15:00+00:00")
        self.assertIsNone(ivs[0].end_message_id)
        self.assertEqual(stats["open_at_end"], 1)
        self.assertAlmostEqual(sum(acc[("2026-12-02", "Луганська_область")].values()) / 60, 75)

    def test_dst_fall_back_hour_can_exceed_60(self):
        # 2026-10-25: Kyiv clocks go 04:00 EEST -> 03:00 EET. 00:00..02:00 UTC = 03:00..03:59 twice
        msgs = [M(1, "2026-10-25T00:00:00+00:00", "🔴 Повітряна тривога\n#X_район"),
                M(2, "2026-10-25T02:00:00+00:00", "🟢 Відбій тривоги\n#X_район")]
        _, _, acc = self._hourly(msgs, "2026-10-25T03:00:00+00:00")
        self.assertAlmostEqual(acc[("2026-10-25", "X_район")][3] / 60, 120)

    def test_end_without_start_ignored(self):
        msgs = [M(1, "2026-06-01T07:00:00+00:00", "🟢 Відбій тривоги\n#A_район")]
        ivs, stats, _ = self._hourly(msgs, "2026-06-01T09:00:00+00:00")
        self.assertEqual(ivs, [])
        self.assertEqual(stats["end_without_start"], 1)


if __name__ == "__main__":
    unittest.main()
