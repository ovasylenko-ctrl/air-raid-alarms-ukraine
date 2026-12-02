# Air raid alarms in Ukraine – hourly dataset

Daily-updated dataset of air raid alerts in Ukraine, built from the official
**"Повітряна тривога"** Telegram channel ([@air_alert_ua](https://t.me/air_alert_ua)).
It is meant for estimating lost learning time and related needs in the education sector.

For every **day × region**, the main table shows how many **minutes of each hour**
(Kyiv time) were under an air raid alert.

## How it works

```
t.me/s/air_alert_ua  ──scrape──▶  data/raw/        every message, unchanged
                                      │ parse (🔴 start / 🟢 end, #hashtag = region)
                                      ▼
                                  data/intervals/  one row per alert
                                      │ split into Kyiv clock hours
                                      ▼
                                  data/hourly/     the analysis table
```

* **GitHub Actions** runs `python -m airalarm update` every night at ~03:17 Kyiv time.
  It fetches only messages newer than the last stored one, appends them to `data/raw`,
  rebuilds the derived tables and commits the changes.
* Scraping uses the channel's public web preview (`t.me/s/…`), so **no Telegram account,
  API key or secret** is needed. The code uses only the Python standard library.
* The derived tables are **rebuilt from the raw archive** each run. An alert that starts
  at 23:40 and ends at 00:25 the next day is therefore always split correctly. The same
  goes for alerts that were still open during the previous run.

## Data files

### `data/hourly/YYYY.csv`: main table

| column | meaning |
|---|---|
| `date` | Kyiv-local date |
| `oblast` | e.g. `Дніпропетровська область`, `м. Київ` |
| `raion` | e.g. `Кам'янський район`; **empty** when the alert was announced for the whole oblast |
| `hromada` | e.g. `Харківська територіальна громада`; **empty** unless the alert was announced for a hromada |
| `admin_level` | level the alert was announced for: **1** = oblast (incl. Crimea, м. Київ, м. Севастополь), **2** = raion, **3** = hromada |
| `pcode` | OCHA COD-AB P-code of that unit (e.g. `UA32`, `UA1204`, `UA6312027`), for joining with other data |
| `h00` … `h23` | minutes under alert during that Kyiv hour (`h08` = 08:00–08:59), 1 decimal |
| `total_min` | minutes under alert that day |
| `has_open_alert` | 1 if the day includes an alert that had not ended when the data was last scraped (the value may still rise) |
| `region_tag` | the channel's original hashtag (for auditing) |

Rows exist only for days with alert time. **A missing row means 0 minutes.**

### What is counted

Only 🔴 **"Повітряна тривога"** and 🟢 **"Відбій тривоги"** messages are counted. Threat
warnings, such as 🟠/🔴🔴 "Загроза ударних БпЛА…" and other "Загроза…" messages, together with
their "Відбій загрози" messages, are dropped at scrape time and never stored. Messages
are classified by their first line, so a threat message that mentions an alert lower down is still
dropped.

### `reference/regions.csv`: region lookup

The hashtags don't name the parent oblast, so this file maps each one to
oblast / raion / hromada, `admin_level` and P-code. It is generated from the **OCHA COD-AB
Ukraine administrative boundaries** (v05, valid from 2025-09-01): 27 oblast-level units,
137 raions and 1,769 hromadas. To regenerate it from a newer release:

```bash
pip install openpyxl
python tools/build_regions.py ukr_admin_boundaries.xlsx
```

Matching rules:
* **Raions** use their current names. Former names used by the channel point to the current
  one, so each raion stays one time series: Новомосковський→Самарівський,
  Красноградський→Берестинський, Червоноградський→Шептицький, Новоград-Волинський→Звягельський,
  Володимир-Волинський→Володимирський, Сєвєродонецький→Сіверськодонецький.
* **Hromadas**: many names repeat across Ukraine (353 hromadas share a name). A tag like
  `#м_Кривий_Ріг_та_Криворізька_територіальна_громада` is matched by its city, which must
  be the hromada's administrative centre. Without a city, the tag is matched by name when
  the name is unique, or else by the one candidate whose centre is an oblast or raion centre.
* Anything that still can't be matched is listed in **`data/unmapped_regions.csv`**, with the
  reason and a link to an example message. Those rows keep their name and `admin_level`, but
  `pcode` (and possibly `oblast`/`raion`) stays empty.

### `data/intervals/YYYY.csv`: one row per alert
`date, oblast, raion, hromada, admin_level, pcode, start_kyiv, end_kyiv, duration_min, is_closed, region_tag, start_message_id, end_message_id`.
Use it to audit the table. The message IDs link to `https://t.me/air_alert_ua/<id>`.

### `data/raw/YYYY/YYYY-MM.csv`: raw archive
`message_id, datetime_utc, text`: air-alert messages only. This is the source of truth; everything else can be rebuilt with `python -m airalarm build`.

### `data/state.json`
Last scrape time, message counts and parse statistics (duplicate starts, ends without a start, open alerts…).

## Getting started

1. Create a GitHub repository and push this code.
2. *Settings → Actions → General → Workflow permissions* → **Read and write**.
3. Fill in history: *Actions → Backfill history → Run workflow* (default: back to 2022-02-24).
   Each run fetches up to 4,000 pages (~80k messages) and saves its progress, so repeat the
   run until the log says it reached the start date. You can also run it locally:
   `python -m airalarm backfill --pages 4000 --since 2022-02-24` and push the `data/` folder.
4. After that, the daily workflow keeps the data current.

Local commands (Python ≥ 3.10, no dependencies):

```bash
python -m airalarm update      # new messages + rebuild
python -m airalarm build       # rebuild tables from data/raw only
python -m unittest discover -s tests
```

## Example: alert minutes during school hours

```python
import pandas as pd
df = pd.concat(pd.read_csv(f) for f in ["data/hourly/2025.csv", "data/hourly/2026.csv"])
df["date"] = pd.to_datetime(df["date"])
school = df[df.date.dt.dayofweek < 5]                       # Mon–Fri (apply the school calendar too)
school = school.assign(lesson_min=school[[f"h{h:02d}" for h in range(8, 15)]].sum(axis=1))
print(school.groupby(["admin_level", "pcode", "oblast", "raion", "hromada"], dropna=False).lesson_min.sum().sort_values(ascending=False).head(20))
```

## Methodology notes and caveats

* **Time** = Telegram publication time of the 🔴/🟢 message, converted to Europe/Kyiv. It can trail
  the real siren by a few seconds.
* **Pairing**: a 🔴 for a region that is already on alert is ignored. A 🟢 with no open alert is
  ignored. Both cases are counted in `state.json`. Multi-region messages (`• … • …`) open or
  close every hashtag they list.
* **Don't sum across levels.** An oblast alert and a raion alert in the same oblast can overlap.
* **`admin_level` is the level of the announcement**, not of the place affected. In 2022 most
  alerts were level 1. Later most are level 2 or 3. Use the P-code prefix (`UA12…` = Dnipropetrovska)
  to roll level 2/3 rows up to their oblast.
* **Long-running alerts** (e.g. occupied territories that are on alert permanently) appear as
  60 minutes every hour. That is correct, but you may want to exclude them from averages.
* **DST**: on the last Sunday of March `h03` does not exist (stays 0). On the last Sunday of October
  the 03:00 hour happens twice, so `h03` can reach 120.
* For validation, you can compare against other alert-history sources (e.g. the alerts.in.ua
  or ukrainealarm.com APIs).
