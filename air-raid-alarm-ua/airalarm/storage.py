"""Raw message archive: data/raw/YYYY/YYYY-MM.csv (partitioned by month, UTC)."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import config, parse
from .scrape import Message

RAW_FIELDS = ["message_id", "datetime_utc", "text"]


def _month_file(dt_iso: str) -> Path:
    return config.RAW_DIR / dt_iso[:4] / f"{dt_iso[:7]}.csv"


def _read_csv(path: Path) -> dict[int, Message]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {int(r["message_id"]): Message(int(r["message_id"]), r["datetime_utc"], r["text"])
                for r in csv.DictReader(f)}


def append_messages(msgs: list[Message]) -> int:
    """Merge new AIR-ALERT messages into the monthly files (threat warnings and any
    other messages are dropped). Returns number of new ids."""
    by_file: dict[Path, list[Message]] = defaultdict(list)
    for m in msgs:
        if not parse.is_air_alert(m.text):
            continue
        by_file[_month_file(m.datetime_utc)].append(m)
    added = 0
    for path, new in by_file.items():
        existing = _read_csv(path)
        before = len(existing)
        for m in new:
            existing[m.message_id] = m
        added += len(existing) - before
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(RAW_FIELDS)
            for k in sorted(existing):
                m = existing[k]
                w.writerow([m.message_id, m.datetime_utc, m.text])
    return added


def load_all() -> list[Message]:
    out: dict[int, Message] = {}
    for p in sorted(config.RAW_DIR.glob("*/*.csv")):
        out.update(_read_csv(p))
    return [out[k] for k in sorted(out)]


def id_range() -> tuple[int, int] | None:
    files = sorted(config.RAW_DIR.glob("*/*.csv"))
    if not files:
        return None
    first = _read_csv(files[0])
    last = _read_csv(files[-1])
    return min(first), max(last)


def read_state() -> dict:
    if config.STATE_FILE.exists():
        return json.loads(config.STATE_FILE.read_text())
    return {}


def write_state(**kw) -> None:
    state = read_state()
    state.update(kw)
    config.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
