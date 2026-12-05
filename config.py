"""
Configuration — all values loaded from environment variables.
Copy env.example to .env and fill in your keys.
"""

import os
from datetime import datetime


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


class Config:
    # --- Telegram ---
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
    # Send the "no new listings" message after every cycle (true) or never (false)
    SEND_NO_CHANGES = _bool("SEND_NO_CHANGES", "true")
    # Attach the listing photo (sendPhoto) when the source provides one
    SEND_PHOTOS = _bool("SEND_PHOTOS", "true")
    ALERT_FIRST_REMINDER_MINUTES = max(1, int(os.getenv("ALERT_FIRST_REMINDER_MINUTES", "10")))
    ALERT_REPEAT_MINUTES = max(5, int(os.getenv("ALERT_REPEAT_MINUTES", "30")))
    PUSHOVER_APP_TOKEN = os.getenv("PUSHOVER_APP_TOKEN", "")
    PUSHOVER_USER_KEY = os.getenv("PUSHOVER_USER_KEY", "")
    PUSHOVER_DELAY_MINUTES = max(1, int(os.getenv("PUSHOVER_DELAY_MINUTES", "10")))
    # At most 30 repeats/hour, within Pushover's 50-repeat ceiling.
    PUSHOVER_RETRY_SECONDS = 120
    PUSHOVER_EXPIRE_SECONDS = 3600

    # --- HTTP server ---
    PORT = int(os.getenv("PORT", "8080"))
    # Required for POST /search and GET /status; only X-Search-Token is accepted.
    SEARCH_TOKEN = os.getenv("SEARCH_TOKEN", "")

    # --- Storage ---
    # Point at a Railway volume (e.g. /data/zeta_listings.db) to survive deploys.
    DB_PATH = os.getenv("DB_PATH", "zeta_listings.db")

    # --- eBay Browse API (OAuth2) ---
    EBAY_APP_ID = os.getenv("EBAY_APP_ID", "")
    EBAY_CLIENT_ID = os.getenv("EBAY_CLIENT_ID", os.getenv("EBAY_APP_ID", ""))
    EBAY_CLIENT_SECRET = os.getenv("EBAY_CLIENT_SECRET", "")

    # --- Schedule ---
    # Hours (comma separated) in SEARCH_TIMEZONE. Default: twice a day at 10:00 and 22:00
    # Romania time (DST handled by the timezone). Legacy SEARCH_HOUR (UTC) is ignored.
    SEARCH_HOURS = os.getenv("SEARCH_HOURS", "10,22")
    SEARCH_TIMEZONE = os.getenv("SEARCH_TIMEZONE", "Europe/Bucharest")
    RUNS_PER_DAY = max(1, len([h for h in SEARCH_HOURS.split(",") if h.strip().isdigit()]))
    # Additive official brand sweep; never invokes paid search providers/Actors.
    REVERB_INCREMENTAL_ENABLED = _bool('REVERB_INCREMENTAL_ENABLED', 'true')

    # --- Google Custom Search (retires 2027-01-01) ---
    GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
    GOOGLE_CSE_ID = os.getenv("GOOGLE_CSE_ID", "")
    # Free quota is 100/day (resets at midnight Pacific). Default budget splits
    # 96 queries across the day's runs: 96 with one run, 48 with two.
    GOOGLE_QUERIES_PER_RUN = int(os.getenv("GOOGLE_QUERIES_PER_RUN", str(max(1, 96 // RUNS_PER_DAY))))
    # Hard daily ceiling, counted per Pacific quota day in SQLite (restarts included)
    GOOGLE_DAILY_QUOTA = int(os.getenv("GOOGLE_DAILY_QUOTA", "96"))
    # Skip the automatic cycle at container start if a cycle already ran less
    # than N hours ago (CLAUDE.md §7: no re-run on restart). Deploy = restart.
    # Preserve the next scheduled search: a deploy late in the interval must
    # not consume that day's remaining Brave requests before the scheduled hour.
    STARTUP_RUN_GUARD_HOURS = float(os.getenv("STARTUP_RUN_GUARD_HOURS", str(max(6, 24 / RUNS_PER_DAY))))
    # Do not run Google again if the previous run was less than N hours ago
    # (protects the quota on container restarts). 10h: an evening deploy run
    # (e.g. 18:00 UTC) must NOT block the next day's 12:00 Bucharest run
    # (09:00 UTC, 15h later) — the Google quota day resets at 07:00 UTC anyway.
    GOOGLE_GUARD_HOURS = int(os.getenv("GOOGLE_GUARD_HOURS", "10"))

    # --- Brave Search API (Google replacement; $5 monthly credit ≈ 1000 queries) ---
    BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "")
    # 32 queries/day × 31 days = 992/month, split across the day's runs
    BRAVE_QUERIES_PER_RUN = int(os.getenv("BRAVE_QUERIES_PER_RUN", str(max(1, 32 // RUNS_PER_DAY))))
    BRAVE_GUARD_HOURS = int(os.getenv("BRAVE_GUARD_HOURS", "10"))
    # Hard monthly ceiling within the published $5 free credit, including retries.
    BRAVE_MONTHLY_QUOTA = min(1000, max(0, int(os.getenv("BRAVE_MONTHLY_QUOTA", "1000"))))

    # Optional independent Google SERP access. Signup credit is ONE-OFF, not monthly.
    # This code cannot buy/top up credits; lifetime reservations survive restarts.
    SERPER_API_KEY = os.getenv('SERPER_API_KEY', '')
    SERPER_TOTAL_CREDITS = max(0, int(os.getenv('SERPER_TOTAL_CREDITS', '2500')))
    SERPER_GUARD_HOURS = max(10, int(os.getenv('SERPER_GUARD_HOURS', '10')))

    # Independent search indexes. No subscription/automatic recharge is enabled
    # by this code. Local reservations include failed/uncertain paid requests.
    TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
    TAVILY_QUERIES_PER_RUN = min(16, max(1, int(os.getenv("TAVILY_QUERIES_PER_RUN", "8"))))
    TAVILY_EXTRA_QUERIES_PER_RUN = min(8, max(0, int(os.getenv("TAVILY_EXTRA_QUERIES_PER_RUN", "8"))))
    TAVILY_ROLLING_CREDITS = min(1000, max(0, int(os.getenv("TAVILY_ROLLING_CREDITS", "1000"))))
    EXA_API_KEY = os.getenv("EXA_API_KEY", "")
    EXA_QUERIES_PER_RUN = min(8, max(1, int(os.getenv("EXA_QUERIES_PER_RUN", "4"))))
    EXA_EXTRA_QUERIES_PER_RUN = min(2, max(0, int(os.getenv("EXA_EXTRA_QUERIES_PER_RUN", "2"))))
    EXA_ROLLING_BUDGET_USD = min(8, max(0, float(os.getenv("EXA_ROLLING_BUDGET_USD", "8"))))
    # Additional public no-JS index; no keys or paid request reservations.
    DUCKDUCKGO_QUERIES_PER_RUN = min(12, max(1, int(os.getenv('DUCKDUCKGO_QUERIES_PER_RUN','8'))))
    DUCKDUCKGO_GUARD_HOURS = max(10, int(os.getenv('DUCKDUCKGO_GUARD_HOURS','10')))
    DETAIL_WORKER_ENABLED = _bool('DETAIL_WORKER_ENABLED', 'true')
    DETAIL_WORKER_BATCH = min(12, max(1, int(os.getenv('DETAIL_WORKER_BATCH', '12'))))
    # Optional fixed-host anonymous reader on the project's private US network.
    # Empty keeps the historical direct/Exa paths. No public proxy or cookies.
    WILLHABEN_READER_URL = os.getenv('WILLHABEN_READER_URL', '')

    # Apify Facebook: invoked by the existing scheduler, never a second cron.
    APIFY_TOKEN = os.getenv("APIFY_TOKEN", "")
    APIFY_ENABLED = _bool("APIFY_ENABLED", "true")
    APIFY_DISCOVERY_TASK_ID = os.getenv("APIFY_DISCOVERY_TASK_ID", "")
    APIFY_DETAILS_TASK_ID = os.getenv("APIFY_DETAILS_TASK_ID", "")
    # Optional existing run read during a one-off deployment verification.
    APIFY_VALIDATION_RUN_ID = os.getenv("APIFY_VALIDATION_RUN_ID", "")
    # Conservative ledger reserves each run's full cap before starting it.
    APIFY_MONTHLY_LIMIT_USD = max(0, float(os.getenv("APIFY_MONTHLY_LIMIT_USD", "5")))
    APIFY_DISCOVERY_CAP_USD = max(0, float(os.getenv("APIFY_DISCOVERY_CAP_USD", "0.065")))
    APIFY_DETAILS_CAP_USD = max(0, float(os.getenv("APIFY_DETAILS_CAP_USD", "0.02")))
    # Extra regions borrow ONLY verified surplus after protecting the original
    # two US searches/details. Neither the account nor aggregate $5 cap grows.
    APIFY_REGIONAL_ENABLED = _bool('APIFY_REGIONAL_ENABLED','true')
    FACEBOOK_NORTH_AMERICA_ENABLED = _bool("FACEBOOK_NORTH_AMERICA_ENABLED", "true")
    # Optional incremental, operator-authorized Actor spend over a rolling 31 days.
    FACEBOOK_NORTH_AMERICA_EXTRA_USD = float(os.getenv("FACEBOOK_NORTH_AMERICA_EXTRA_USD", "0"))
    FACEBOOK_NORTH_AMERICA_PILOT_USD = float(os.getenv("FACEBOOK_NORTH_AMERICA_PILOT_USD", "0"))
    APIFY_REGIONAL_CAP_USD = 0.027
    APIFY_REGIONAL_MONTHLY_LIMIT_USD = 1.7
    APIFY_GUARD_HOURS = max(1, float(os.getenv("APIFY_GUARD_HOURS", "10")))
    APIFY_DETAIL_TTL_HOURS = max(1, float(os.getenv("APIFY_DETAIL_TTL_HOURS", "72")))
    # Kept off until a protected live pilot validates the exact Actor/schema.
    APIFY_LEBONCOIN_ENABLED = _bool('APIFY_LEBONCOIN_ENABLED', 'false')
    APIFY_LEBONCOIN_MONTHLY_LIMIT_USD = max(0,float(os.getenv('APIFY_LEBONCOIN_MONTHLY_LIMIT_USD','2')))
    # Years in titles/bodies are often purchase/auction dates, not manufacture years.
    FILTER_TEXT_YEARS = _bool("FILTER_TEXT_YEARS", "false")

    # --- US egress proxy (http://user:pass@host:port) for sites that block
    # European datacenter IPs: Guitar Center, Facebook Marketplace, ... ---
    US_PROXY_URL = os.getenv("US_PROXY_URL", "")
    # Filled at startup by main.detect_egress(): ISO country of the container's
    # public IP (e.g. "US", "NL"). Lets US-only scrapers run without a proxy
    # when Railway already places the container in the US.
    EGRESS_COUNTRY = os.getenv("EGRESS_COUNTRY", "")

    @classmethod
    def has_us_egress(cls) -> bool:
        return bool(cls.US_PROXY_URL) or cls.EGRESS_COUNTRY.upper() == "US"

    # --- Filters ---
    MIN_PRICE = float(os.getenv("MIN_PRICE", "0"))
    MAX_PRICE = float(os.getenv("MAX_PRICE", "99999"))
    # "used" (default — re-enabled 2026-09-10 after a one-day trial with "all"
    #   flooded the owner with new dealer stock): drop listings the platform
    #   marks as new / brand new / open box, listings from new-stock dealers and
    #   titles with shop language. Any model/year is fine as long as it is second-hand.
    # "all": no condition filtering.
    CONDITION = os.getenv("CONDITION", "used").strip().lower()
    # Sellers / shops / domains that sell NEW Zeta stock — never alert their listings
    # (comma separated, matched case-insensitively against seller name, shop slug, URL host).
    # Only the manufacturer by default: dealers such as Electric Violin Shop also
    # sell trade-ins, and their NEW stock is already dropped by the condition check.
    EXCLUDED_SELLERS = [
        s.strip().lower() for s in os.getenv(
            "EXCLUDED_SELLERS", "zetaviolins,zeta violins,zetamusic.com",
        ).split(",") if s.strip()
    ]
    # Weekly digest (active listings + price stats): weekday in SEARCH_TIMEZONE,
    # sent right after the search of that day. "" disables it.
    WEEKLY_DIGEST_DAY = os.getenv("WEEKLY_DIGEST_DAY", "sun").strip().lower()
    # Run the reachability diagnostic at startup (logs which blocked sites answer from here)
    STARTUP_DIAGNOSTICS = _bool("STARTUP_DIAGNOSTICS", "true")

    # Excluded countries/regions (owner is in Romania, not buying local)
    EXCLUDED_LOCATIONS = ["Romania"]
    EXCLUDED_COUNTRY_CODES = ["RO"]

    # --- Year filter ---
    # MIN_YEAR = manufacture year lower bound (Zeta started ~1987).
    # MAX_YEAR = upper bound for TEXT mentions. Defaults to NEXT year so that
    # "bought in 2027" is never dropped once the calendar turns.
    MIN_YEAR = int(os.getenv("MIN_YEAR", "1980"))
    MAX_YEAR = int(os.getenv("MAX_YEAR", str(datetime.utcnow().year + 1)))

    # --- Alerts ---
    # Re-alert a known listing when its price drops by at least this percent
    PRICE_DROP_PCT = float(os.getenv("PRICE_DROP_PCT", "15"))
    # Warn on Telegram when a configured scraper fetched 0 items for N cycles in a row
    WATCHDOG_ZERO_STREAK = int(os.getenv("WATCHDOG_ZERO_STREAK", "3"))

    # --- Runtime hardening ---
    SCRAPER_TIMEOUT_SEC = int(os.getenv("SCRAPER_TIMEOUT_SEC", "900"))
    SCRAPER_RETRIES = int(os.getenv("SCRAPER_RETRIES", "1"))
    SCRAPER_CONCURRENCY = int(os.getenv("SCRAPER_CONCURRENCY", "4"))

    # --- Reddit API (praw) — optional, scraper skips if unset ---
    REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID", "")
    REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET", "")
    REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "ZetaViolinHunter/1.0")

    # Personal Access Token: sent only to the fixed Reverb API using Bearer.
    # Anonymous access is not guaranteed; never expose this value in logs.
    REVERB_API_TOKEN = os.getenv("REVERB_API_TOKEN", "")

    # --- OpenAI API (kept for reference, AI re-verification removed) ---
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

    # --- Craigslist coverage tuning ---
    # Internal request concurrency against sapi.craigslist.org (4-16)
    CRAIGSLIST_CONCURRENCY = int(os.getenv("CRAIGSLIST_CONCURRENCY", "10"))
    # 0 = all areas of the selected countries (413 US + ~55 CA)
    CRAIGSLIST_MAX_US_CITIES = int(os.getenv("CRAIGSLIST_MAX_US_CITIES", "0"))
    # Craigslist country codes to crawl (from reference.craigslist.org/Areas)
    CRAIGSLIST_COUNTRIES = os.getenv("CRAIGSLIST_COUNTRIES", "US,CA")
