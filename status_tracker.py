"""
Status tracker — records per-scraper stats in SQLite for the /status
dashboard endpoint and for the watchdog (consecutive zero/error streaks).
"""

import logging
import json
from datetime import datetime
from database import connect
from source_policy import DISABLED_SCRAPERS

log = logging.getLogger(__name__)


class StatusTracker:
    def __init__(self):
        self.conn = connect()
        self._init_tables()
        self._cycle_stats = {}
        self._cycle_start = None

    def _init_tables(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS scraper_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scraper TEXT,
                raw_count INTEGER,
                filtered_count INTEGER,
                new_count INTEGER,
                ai_rejected INTEGER DEFAULT 0,
                sent_count INTEGER DEFAULT 0,
                error TEXT,
                duration_sec REAL,
                run_at TEXT
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS cycle_summary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                total_scrapers INTEGER,
                total_raw INTEGER,
                total_new INTEGER,
                total_sent INTEGER,
                total_ai_rejected INTEGER DEFAULT 0,
                duration_sec REAL,
                run_at TEXT
            )
        """)
        self.conn.commit()
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(scraper_stats)")}
        if "details" not in columns:
            self.conn.execute("ALTER TABLE scraper_stats ADD COLUMN details TEXT DEFAULT '{}'")
            self.conn.commit()
        cycle_columns = {row[1] for row in self.conn.execute('PRAGMA table_info(cycle_summary)')}
        if 'work_kind' not in cycle_columns:
            self.conn.execute("ALTER TABLE cycle_summary ADD COLUMN work_kind TEXT DEFAULT 'legacy'")
            self.conn.commit()

    def start_cycle(self, work_kind: str = 'legacy'):
        self._cycle_start = datetime.utcnow()
        self._cycle_stats = {}
        self._work_kind = work_kind

    def record_scraper(self, name: str, raw: int, new: int,
                       error: str = "", duration: float = 0, details: dict = None):
        self._cycle_stats[name] = {"raw": raw, "new": new, "error": error, "duration": duration}
        try:
            self.conn.execute("""
                INSERT INTO scraper_stats
                (scraper, raw_count, new_count, error, duration_sec, run_at, details)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (name, raw, new, error, duration, datetime.utcnow().isoformat(), json.dumps(details or {})))
            self.conn.commit()
        except Exception as e:
            log.warning(f"Status record error: {e}")

    def end_cycle(self, total_sent: int, total_ai_rejected: int = 0):
        if not self._cycle_start:
            return
        duration = (datetime.utcnow() - self._cycle_start).total_seconds()
        total_raw = sum(max(0, s["raw"]) for s in self._cycle_stats.values())
        total_new = sum(s["new"] for s in self._cycle_stats.values())
        try:
            self.conn.execute("""
                INSERT INTO cycle_summary
                (total_scrapers, total_raw, total_new, total_sent,
                 total_ai_rejected, duration_sec, run_at, work_kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (sum(s["raw"] >= 0 for s in self._cycle_stats.values()), total_raw, total_new,
                  total_sent, total_ai_rejected, duration, self._cycle_start.isoformat(), self._work_kind))
            self.conn.commit()
        except Exception as e:
            log.warning(f"Cycle summary record error: {e}")

    def last_cycle_started(self):
        """datetime of the most recent recorded cycle start, or None."""
        try:
            row = self.conn.execute("SELECT run_at FROM cycle_summary ORDER BY id DESC LIMIT 1").fetchone()
            return datetime.fromisoformat(row[0]) if row and row[0] else None
        except Exception as e:
            log.warning(f"last cycle lookup error: {e}")
            return None

    def last_scheduled_cycle_started(self):
        """An auxiliary/cache-only run cannot conceal a missing scheduled cycle.

        Upgrade fallback accepts legacy cycles only near an actual local slot;
        it never rewrites or labels old ledger rows as scheduled work.
        """
        from config import Config
        from datetime import timezone
        from zoneinfo import ZoneInfo
        hours = {int(h) for h in Config.SEARCH_HOURS.split(',') if h.strip().isdigit()}
        for timestamp, kind in self.conn.execute('SELECT run_at,work_kind FROM cycle_summary ORDER BY id DESC LIMIT 200'):
            if not timestamp or kind == 'auxiliary':
                continue
            date = datetime.fromisoformat(timestamp)
            if kind == 'core':
                return date
            local = date.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(Config.SEARCH_TIMEZONE))
            minutes = local.hour*60 + local.minute
            if any(abs(minutes-hour*60) <= 5 for hour in hours):
                return date
        return None

    def get_streaks(self, lookback: int = 0) -> dict:
        """For each scraper: number of consecutive most-recent cycles with
        raw_count == 0 ('zero') and with an error ('error'). Scan until each
        streak ends, rather than capping it at a repeated notification milestone.
        An explicit positive lookback still limits the scan for callers."""
        streaks = {}
        try:
            names = [r[0] for r in self.conn.execute("SELECT DISTINCT scraper FROM scraper_stats")]
            for name in names:
                if name in DISABLED_SCRAPERS:
                    continue
                query = """
                    SELECT raw_count, error, details FROM scraper_stats
                    WHERE scraper = ? ORDER BY id DESC
                """
                params = (name,)
                if lookback > 0:
                    query += " LIMIT ?"
                    params = (name, lookback)
                rows = self.conn.execute(query, params)
                zero = err = 0
                zero_open = error_open = True
                for raw, error, details in rows:
                    if raw is not None and raw < 0:
                        continue  # skipped cycle (quota guard / unconfigured): neither counts nor resets
                    if error_open:
                        if error:
                            err += 1
                        else:
                            error_open = False
                    if zero_open:
                        healthy_empty = json.loads(details or "{}").get("requests_ok", 0) > 0 and not error
                        if (raw or 0) == 0 and not healthy_empty:
                            zero += 1
                        else:
                            zero_open = False
                    if not zero_open and not error_open:
                        break
                streaks[name] = {"zero": zero, "error": err}
        except Exception as e:
            log.warning(f"Streak calc error: {e}")
        return streaks

    def get_status(self) -> dict:
        """Get comprehensive bot status for /status endpoint."""
        status = {
            "bot": "Zeta Violin Hunter",
            "status": "running",
            "generated_at": datetime.utcnow().isoformat() + "Z",
        }
        try:
            row = self.conn.execute("""
                SELECT total_scrapers, total_raw, total_new, total_sent,
                       total_ai_rejected, duration_sec, run_at, work_kind
                FROM cycle_summary ORDER BY id DESC LIMIT 1
            """).fetchone()
            if row:
                status["last_cycle"] = {
                    "scrapers_ran": row[0],
                    "raw_listings": row[1],
                    "new_listings": row[2],
                    "sent_to_telegram": row[3],
                    "scrapers_in_error": row[4],
                    "duration_seconds": round(row[5], 1),
                    "run_at": row[6],
                    "work_kind": row[7],
                }

            cur = self.conn.execute("""
                SELECT scraper, raw_count, new_count, error, duration_sec, run_at, details
                FROM scraper_stats
                WHERE id IN (SELECT MAX(id) FROM scraper_stats GROUP BY scraper)
                ORDER BY scraper
            """)
            streaks = self.get_streaks()
            scrapers = {}
            for row in cur.fetchall():
                if row[0] in DISABLED_SCRAPERS:
                    continue  # retained historical rows are not active coverage
                scrapers[row[0]] = {
                    "raw": row[1],
                    "new": row[2],
                    "error": row[3] or None,
                    "coverage_state": ("skipped" if row[1] is not None and row[1] < 0 else
                                       "partial" if row[3] and (row[1] or 0) > 0 else
                                       "error" if row[3] else "ok"),
                    "duration_sec": round(row[4], 1) if row[4] else 0,
                    "last_run": row[5],
                    "zero_streak": streaks.get(row[0], {}).get("zero", 0),
                    "error_streak": streaks.get(row[0], {}).get("error", 0),
                    "details": json.loads(row[6] or "{}"),
                }
            status["scrapers"] = scrapers
            from config import Config
            status["schedule"] = {"hours": Config.SEARCH_HOURS, "timezone": Config.SEARCH_TIMEZONE}
            from provider_state import read
            status['native_mail'] = {'poll': read('native_mail:health', {}),
                                     'verification': read('native_mail:verification', {})}
            status['visual_search'] = {key:read('visual:'+key+':health',{}) for key in ('native','index','worker')}
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_queue'").fetchone():
                status['visual_search']['photo_review_saved'] = self.conn.execute(
                    "SELECT count(*) FROM discovery_queue WHERE namespace='visual:review'").fetchone()[0]
            status['reverb_incremental'] = {'enabled':Config.REVERB_INCREMENTAL_ENABLED,'minute':15,
                                          'minutes':[0,15,30,45], 'reopened':read('reverb:recheck:health',{}),
                                          'last_attempt':read('reverb:incremental:health',{}),
                                          'changes_scheduled_cycle':False}
            core = self.conn.execute("SELECT id,run_at,total_raw,total_sent FROM cycle_summary WHERE work_kind='core' ORDER BY id DESC LIMIT 1").fetchone()
            status['last_scheduled_cycle'] = (dict(zip(('id','run_at','raw','sent'),core)) if core else None)
            from pipeline_health import snapshot as pipeline_snapshot
            status['delivery_pipeline'] = pipeline_snapshot(self.conn)
            status["budgets"] = {"google_per_day": min(96, Config.GOOGLE_DAILY_QUOTA), "brave_per_month": Config.BRAVE_MONTHLY_QUOTA}
            from resource_monitor import snapshot
            status["resources"] = snapshot()
            from source_review import bind
            holds = bind(self.conn)
            held_pending = 0
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending_alerts'").fetchone():
                held_pending = self.conn.execute("""SELECT count(*) FROM pending_alerts
                    WHERE source_review_held(CASE WHEN url LIKE 'drop:%' THEN substr(url,6) ELSE url END)""").fetchone()[0]
            status['source_review'] = {'held_hosts':sorted(holds),'retained_delivery_items':held_pending}
            from alert_receipts import AlertReceipts
            receipts = AlertReceipts()
            try:
                status["telegram"] = {
                    "unacknowledged_alerts": receipts.pending_count(Config.TELEGRAM_CHAT_ID),
                    "first_reminder_minutes": Config.ALERT_FIRST_REMINDER_MINUTES,
                    "repeat_minutes": Config.ALERT_REPEAT_MINUTES,
                    "delivery_retry_seconds": 60,
                }
            finally:
                receipts.close()

            row = self.conn.execute("""
                SELECT COUNT(*), SUM(total_raw), SUM(total_sent) FROM cycle_summary
            """).fetchone()
            if row:
                status["all_time"] = {
                    "total_cycles": row[0] or 0,
                    "total_raw_listings": row[1] or 0,
                    "total_sent": row[2] or 0,
                }

            from filters import is_zeta_violin, has_noise
            prices = [price for price, title in self.conn.execute(
                "SELECT price_usd, title FROM price_history WHERE price_usd > 50 AND comparison_group != ''")
                if is_zeta_violin(title) and not has_noise(title)]
            if prices:
                status["price_stats"] = {
                    "total_tracked": len(prices),
                    "avg_usd": round(sum(prices) / len(prices), 2),
                    "min_usd": round(min(prices), 2),
                    "max_usd": round(max(prices), 2),
                }
        except Exception as e:
            status["error"] = str(e)
        return status

    def close(self):
        self.conn.close()
