"""Project-wide settings."""
from pathlib import Path
from zoneinfo import ZoneInfo

CHANNEL = "air_alert_ua"                     # official "Повітряна тривога" channel
PREVIEW_URL = f"https://t.me/s/{CHANNEL}"    # public web preview, no Telegram account needed

KYIV = ZoneInfo("Europe/Kyiv")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW_DIR = DATA / "raw"                # data/raw/YYYY/YYYY-MM.csv   – every message, as scraped
INTERVALS_DIR = DATA / "intervals"    # data/intervals/YYYY.csv    – one row per alert (start/end)
HOURLY_DIR = DATA / "hourly"          # data/hourly/YYYY.csv       – the analysis table
STATE_FILE = DATA / "state.json"      # last successful scrape time
UNMAPPED_FILE = DATA / "unmapped_regions.csv"  # hashtags missing from reference/regions.csv
REGIONS_FILE = ROOT / "reference" / "regions.csv"

# Polite scraping
REQUEST_DELAY_S = 1.0
MAX_RETRIES = 6
USER_AGENT = (
    "Mozilla/5.0 (compatible; air-raid-alarms-ukraine/1.0; "
    "+https://github.com/ovasylenko-ctrl/air-raid-alarms-ukraine) research dataset for education-sector needs assessment"
)
