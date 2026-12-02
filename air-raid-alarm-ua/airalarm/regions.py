"""Map channel hashtags to oblast / raion / hromada + admin level + P-code.

The lookup, reference/regions.csv, is generated from the OCHA COD-AB Ukraine workbook
(see tools/build_regions.py). Admin levels follow COD-AB:
    1 = oblast (incl. Crimea, м. Київ, м. Севастополь)   2 = raion   3 = hromada

Hashtag forms seen in the channel:
    #Київська_область  #м_Київ  #Камянський_район
    #м_Запоріжжя_та_Запорізька_територіальна_громада
Hromada names repeat across Ukraine (e.g. nine "Миколаївська"), so a hromada is matched by
  1. the city in the tag ("м. Запоріжжя") = the hromada's administrative centre, else
  2. the name stem alone when it is unique, else
  3. the only candidate whose centre is an oblast or raion centre.
Anything still ambiguous or unknown is reported in data/unmapped_regions.csv.
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from . import config, parse


@dataclass(frozen=True)
class Place:
    oblast: str
    raion: str
    hromada: str
    admin_level: int | None   # 1, 2, 3 (None if the tag's level cannot be told)
    pcode: str
    mapped: bool
    note: str = ""            # why a tag is unmapped


def display_from_tag(tag: str) -> str:
    s = tag.replace("_", " ")
    return "м. " + s[2:] if s.startswith("м ") else s


def level_of_tag(tag: str) -> int | None:
    return {"oblast": 1, "city": 1, "raion": 2, "hromada": 3}.get(parse.region_level(tag))


@lru_cache(maxsize=1)
def _index():
    by_name: dict[str, Place] = {}                 # levels 1–2
    hrom: dict[str, list[tuple[Place, str, int]]] = defaultdict(list)   # stem -> (place, centre, centre_level)
    with config.REGIONS_FILE.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            lvl = int(r["admin_level"])
            p = Place(r["oblast"], r["raion"], r["hromada"], lvl, r["pcode"], True)
            names = [r["match_name"]] + [a for a in r["aliases"].split(";") if a]
            if lvl in (1, 2):
                for n in names:
                    by_name[parse.key(n)] = p
            else:
                clvl = int(r["center_level"]) if r["center_level"] else 9
                for n in names:
                    hrom[parse.key(n)].append((p, parse.key(r["center"]), clvl))
    # short city forms used by the channel
    for alias, target in (("м_київ", "м_київ"), ("київ", "м_київ"),
                          ("м_севастополь", "м_севастополь"), ("крим", "автономна_республіка_крим")):
        if target in by_name:
            by_name.setdefault(alias, by_name[target])
    return by_name, hrom


_HROMADA_RE = re.compile(r"^(?:м_(?P<city>.+?)_та_)?(?P<stem>[^_]+(?:_[^_]+)*?)_(?:територіальна_)?громада$")


def _resolve_hromada(k: str) -> Place | str:
    _, hrom = _index()
    m = _HROMADA_RE.match(k)
    if not m:
        return "cannot parse hromada tag"
    stem, city = m.group("stem"), m.group("city")
    cands = hrom.get(stem, [])
    if not cands:
        return "hromada name not in COD-AB"
    if city:
        by_city = [c for c in cands if c[1] == city]
        if len(by_city) == 1:
            return by_city[0][0]
    if len(cands) == 1:
        return cands[0][0]
    major = [c for c in cands if c[2] <= 2]
    if len(major) == 1:
        return major[0][0]
    return "ambiguous: " + ", ".join(c[0].pcode for c in cands)


@lru_cache(maxsize=None)
def resolve(tag: str) -> Place:
    by_name, _ = _index()
    k = parse.key(tag)
    if "громада" in k:
        res = _resolve_hromada(k)
    else:
        res = by_name.get(k, "name not in COD-AB")
    if isinstance(res, Place):
        return res
    lvl = level_of_tag(tag)
    name = display_from_tag(tag)
    cols = {1: (name, "", ""), 2: ("", name, ""), 3: ("", "", name)}.get(lvl, ("", "", ""))
    return Place(*cols, admin_level=lvl, pcode="", mapped=False, note=res)
