# Learning losses by raion

`learning_losses_raion.csv` has one row per raion and day, built from the
[official alarms dataset](https://github.com/Vadimkin/ukrainian-air-raid-sirens-dataset).

| Column | Meaning |
|---|---|
| Oblast, Raion | names as in the source; Kyiv City is one unit |
| Date | calendar day, Kyiv time |
| Alarms_00_08 | alarm minutes from 00:00 to 08:00 |
| Alarms_08_18 | alarm minutes from 08:00 to 18:00 **minus 120 minutes of breaks**, never below 0 |
| Alarms_18_24 | alarm minutes from 18:00 to 24:00 |
| # of alarms | separate alarms active on that day |

## Rules

- **Oblast-wide alarms count for every raion of the oblast.** Most alarms were oblast-wide until autumn 2025.
- **Hromada alarms are not counted**, because they cover only part of a raion. In Kharkivskyi raion one
  lasted from May 2024 to January 2026. `--include-hromada` counts them for the whole raion.
- **Overlapping alarms are merged**, so no minute counts twice.
- An alarm that crosses midnight counts in `# of alarms` on both days.
- Every raion has a row for every day, with zeros when there was no alarm. All days are included, also
  weekends and holidays.
- Raions renamed in the source are joined: Novomoskovskyi = Samarivskyi, Novohrad-Volynskyi = Zviahelskyi.

## Rows left out (unknown, not zero)

- Days when the source has a nationwide hole of more than 48 hours: 2026-08-29 to 09-02 and
  2026-09-07 to 11-01. They return by themselves once the source fills the hole.
- Raion-days under a raion alarm longer than 24 hours outside Chernihiv, Dnipropetrovsk, Donetsk, Kharkiv,
  Kherson, Sumy and Zaporizhzhia oblasts. Such an alarm most likely has no recorded end (for example
  Uzhhorodskyi raion, 1 to 13 November 2026). The script prints the list.
- Luhansk oblast and Crimea: the source leaves out their permanent alarms.
- The first and the last day in the source, which are incomplete.

## Run

```bash
python learning_losses/build.py                       # Python 3.9+, no packages needed
python learning_losses/build.py --since 2025-12-01    # shorter table
python -m unittest discover -s learning_losses -p "test_*.py"
```

Each run rebuilds the whole table. `.github/workflows/learning-losses.yml` runs it daily.
