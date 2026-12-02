"""Turn raw message text into structured events.

Observed formats (channel @air_alert_ua):
  2022–2023:  "🔴 Повітряна тривога в Київська область\nСлідкуйте ...\n#Київська_область"
  2024–now:   "🔴 08:57 Повітряна тривога в Сумський район\n#Сумський_район"
              "🟢 08:38 Відбій тривоги в Кам’янський район.\n#Камянський_район"
              multi-region: "🔴 08:54 Повітряна тривога в • Кальміуський район • ...\n#Кальміуський_район #..."
              threats:      "🟠 08:50 Загроза ударних БпЛА ...\n#м_Харків_та_Харківська_територіальна_громада"
Only 🔴 "Повітряна тривога" / 🟢 "Відбій тривоги" messages are used. Threat warnings
("Загроза ударних БпЛА", missiles, artillery …) are dropped before storage.
Region identity = the hashtag (stable across both formats), mapped to
oblast/raion/hromada with reference/regions.csv. The time stamp used is the
Telegram post time, not the HH:MM in the text (which old messages do not have).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

HASHTAG_RE = re.compile(r"#([\w\-’'ʼ]+)")
REGION_AFTER_V_RE = re.compile(r"(?:тривога|тривоги)\s+в\s+(.+?)(?:[.!\n]|$)", re.IGNORECASE)

ALERT_START = "alert_start"
ALERT_END = "alert_end"
THREAT_START = "threat_start"
THREAT_END = "threat_end"
OTHER = "other"


@dataclass
class Event:
    message_id: int
    datetime_utc: str
    kind: str
    regions: list[str]


def headline(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def classify(text: str) -> str:
    """Classify by the first line only, so a threat message that mentions an alert
    further down (or vice versa) is not miscounted. Threat warnings (drones, missiles,
    artillery, "Загроза …") are never treated as air alerts."""
    h = headline(text).lower().replace("’", "'")
    if "загроз" in h:
        return THREAT_END if "відбій" in h else THREAT_START
    if "відбій тривоги" in h:
        return ALERT_END
    if "повітряна тривога" in h:
        return ALERT_START
    return OTHER


def is_air_alert(text: str) -> bool:
    return classify(text) in (ALERT_START, ALERT_END)


def _normalise_name(name: str) -> str:
    name = re.sub(r"[’'`ʼ.]", "", name.strip())
    return re.sub(r"[\s\-]+", "_", name)


def key(name_or_tag: str) -> str:
    """Comparable key for a hashtag or an official name: 'Кам’янський район',
    '#Камянський_район' and 'Камянський-район' all map to 'камянський_район'."""
    return _normalise_name(name_or_tag.lstrip("#")).strip("_").lower()


def regions(text: str) -> list[str]:
    tags = [_normalise_name(t).strip("_") for t in HASHTAG_RE.findall(text)]
    if tags:
        return list(dict.fromkeys(tags))           # keep order, drop duplicates
    m = REGION_AFTER_V_RE.search(text)               # fallback if a message has no hashtag
    if not m:
        return []
    parts = [p for p in re.split(r"\s*•\s*", m.group(1)) if p.strip()]
    return [_normalise_name(p) for p in parts]


def region_level(tag: str) -> str:
    low = tag.lower()
    if "громада" in low:
        return "hromada"
    if low.endswith("_район"):
        return "raion"
    if low.endswith("_область") or "крим" in low:
        return "oblast"
    if low.startswith("м_"):
        return "city"
    return "other"


def to_event(message_id: int, datetime_utc: str, text: str) -> Event:
    return Event(message_id, datetime_utc, classify(text), regions(text))
