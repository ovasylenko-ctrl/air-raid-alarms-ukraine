"""Regenerate reference/regions.csv from the OCHA COD-AB Ukraine workbook.

    pip install openpyxl
    python tools/build_regions.py path/to/ukr_admin_boundaries.xlsx

Source: OCHA Common Operational Dataset – Administrative Boundaries, Ukraine
(sheets ukr_admin1, ukr_admin2, ukr_admin3, ukr_admincapitals; v05, valid from 2025-09-01).
Only the maintainer needs openpyxl; the daily pipeline reads the generated CSV.

Output columns:
  admin_level  1 = oblast (incl. Crimea, Kyiv, Sevastopol), 2 = raion, 3 = hromada
  pcode        COD-AB P-code of the unit (UA05, UA0502, UA0502003 …)
  oblast, raion, hromada   names written to the dataset
  match_name   name used to match the channel's hashtags (hromadas: name stem, e.g. "Запорізька")
  aliases      former names (;-separated) that the channel may have used
  center       administrative centre (hromadas only), used to tell same-named hromadas apart
  center_level 0 capital, 1 oblast centre, 2 raion centre, 3 hromada centre
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parent.parent / "reference" / "regions.csv"

# Raions renamed in 2021–2024 – the channel used the old names before renaming.
RAION_ALIASES = {
    "Самарівський": ["Новомосковський"],
    "Шептицький": ["Червоноградський"],
    "Берестинський": ["Красноградський"],
    "Звягельський": ["Новоград-Волинський"],
    "Володимирський": ["Володимир-Волинський"],
    "Сіверськодонецький": ["Сєвєродонецький"],
}


def oblast_name(n1: str) -> str:
    if n1 in ("Київ", "Севастополь"):
        return f"м. {n1}"
    if n1.startswith("Автономна"):
        return n1
    return f"{n1} область"


def raion_name(n2: str, adm1: str) -> str:
    if n2 == adm1 and n2 in ("Київ", "Севастополь"):   # city-level "raion" of Kyiv / Sevastopol
        return ""
    return n2 if not n2.endswith("ий") else f"{n2} район"


def sheet(wb, name):
    it = wb[name].iter_rows(values_only=True)
    head = next(it)
    return [dict(zip(head, r)) for r in it if r and r[0]]


def main(xlsx: str) -> None:
    wb = openpyxl.load_workbook(xlsx, read_only=True)
    a1, a2, a3 = sheet(wb, "ukr_admin1"), sheet(wb, "ukr_admin2"), sheet(wb, "ukr_admin3")
    centers = {}
    for c in sheet(wb, "ukr_admincapitals"):
        lvl = int(c["adm_p_lvl"])
        cur = centers.get(c["adm3_pcode"])
        if cur is None or lvl < cur[1]:
            centers[c["adm3_pcode"]] = (c["name_1"], lvl)

    rows = []
    for r in a1:
        o = oblast_name(r["adm1_name1"])
        rows.append([1, r["adm1_pcode"], o, "", "", o, "", "", ""])
    for r in a2:
        o = oblast_name(r["adm1_name1"])
        rn = raion_name(r["adm2_name1"], r["adm1_name1"])
        if not rn:
            continue
        aliases = ";".join(f"{a} район" for a in RAION_ALIASES.get(r["adm2_name1"], []))
        rows.append([2, r["adm2_pcode"], o, rn, "", rn, aliases, "", ""])
    for r in a3:
        o = oblast_name(r["adm1_name1"])
        rn = raion_name(r["adm2_name1"], r["adm1_name1"])
        h = f"{r['adm3_name1']} територіальна громада"
        old = r.get("adm3_name1_old") or ""
        center, clvl = centers.get(r["adm3_pcode"], ("", ""))
        rows.append([3, r["adm3_pcode"], o, rn, h, r["adm3_name1"], old, center, clvl])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["admin_level", "pcode", "oblast", "raion", "hromada",
                    "match_name", "aliases", "center", "center_level"])
        w.writerows(rows)
    n = [sum(1 for x in rows if x[0] == lvl) for lvl in (1, 2, 3)]
    print(f"Wrote {OUT}: {n[0]} oblast-level, {n[1]} raions, {n[2]} hromadas")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
