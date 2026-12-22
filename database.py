"""
SQLite database — seen listings (dedup), live-listing activity, alert log,
liveness cache. Path comes from Config.DB_PATH (point it at a Railway volume
to survive deploys). WAL mode + busy timeout so the 6 connections the bot
opens per cycle never raise "database is locked".
"""

import os
import sqlite3
import time
import json
import logging
from datetime import datetime, timedelta
from config import Config
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

log = logging.getLogger(__name__)

DB_PATH = Config.DB_PATH


def reverb_reopening_after(url,delivered_at,conn):
    from reverb_api import _web_id
    from datetime import timezone
    ident = _web_id(url)
    if not ident or not delivered_at or not conn.execute("SELECT 1 FROM sqlite_master WHERE name='provider_state'").fetchone():
        return False
    try:
        delivered = datetime.fromisoformat(delivered_at)
        stamp = (delivered if delivered.tzinfo else delivered.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError,TypeError):
        return False
    row = conn.execute('SELECT value FROM provider_state WHERE key=?',('reverb:reopened:'+ident,)).fetchone()
    return bool(row and float(row[0]) > stamp)


def canonical_url(url: str) -> str:
    """Remove tracking, fragments and marketplace locale aliases, not item IDs."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if host == 'auctions.gardinerhoulgate.co.uk' and path.startswith('/catalogue/lot/'):
        path = path.removesuffix('/share-email')
    if host == "reverb.com":
        import re
        match = re.search(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?item/(\d+)", path, re.I)
        if match:
            path = f"/item/{match.group(1)}"
    if host == "prod-seo.govdeals.com":
        host = "govdeals.com"
    if host in ("govdeals.com", "allsurplus.com"):
        import re
        path = re.sub(r"^/[a-z]{2}(?:-[a-z]{2})?(?=/asset/)", "", path, flags=re.I)
    if host.startswith("ebay."):
        import re
        match = re.search(r"/itm/(?:[^/]+/)?(\d+)", path)
        if match:
            host, path = "ebay.com", f"/itm/{match.group(1)}"
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")
             and k.lower() not in ("fbclid", "gclid", "ref", "referrer", "source", "campaign", "srsltid")]
    return urlunsplit(("https", host, path, urlencode(sorted(query)), ""))


def connect() -> sqlite3.Connection:
    """Open the shared SQLite file, creating its directory if needed."""
    directory = os.path.dirname(os.path.abspath(DB_PATH))
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as e:
        log.warning(f"Could not create DB directory {directory}: {e}")
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.DatabaseError as e:
        log.debug(f"PRAGMA setup skipped: {e}")
    return conn


def delivery_url(url: str) -> str:
    from facebook_discovery import item_id
    identifier = item_id(url)
    if identifier:
        return 'https://facebook.com/marketplace/item/' + identifier
    return canonical_url(url)


class Database:
    def __init__(self):
        self.conn = connect()
        self._init()

    def _init(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS seen_listings (
                id TEXT PRIMARY KEY,
                platform TEXT,
                title TEXT,
                price TEXT,
                location TEXT,
                url TEXT,
                data TEXT,
                first_seen TEXT
            )
        """)
        # Every cycle in which a listing passed the filters — powers /active,
        # the weekly digest and "sold" detection.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS listing_activity (
                id TEXT PRIMARY KEY,
                platform TEXT,
                title TEXT,
                price TEXT,
                url TEXT,
                first_seen TEXT,
                last_seen TEXT
            )
        """)
        # Alerts actually DELIVERED — used for cross-platform dedup and price drops.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id TEXT PRIMARY KEY,
                platform TEXT,
                title TEXT,
                price_usd REAL,
                url TEXT,
                alerted_at TEXT
            )
        """)
        # Search-engine hits found dead by a page marker: re-checked after a TTL
        # instead of being buried forever in seen_listings.
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS liveness_cache (
                id TEXT PRIMARY KEY,
                reason TEXT,
                checked_at TEXT
            )
        """)
        self.conn.commit()
        self.conn.execute("""CREATE TABLE IF NOT EXISTS delivered_urls (
            url TEXT PRIMARY KEY, listing_id TEXT, delivered_at TEXT)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS pending_alerts (
            url TEXT PRIMARY KEY, payload TEXT NOT NULL, queued_at TEXT NOT NULL)""")
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(delivered_urls)")}
        if "auction_end" not in columns:
            self.conn.execute("ALTER TABLE delivered_urls ADD COLUMN auction_end TEXT DEFAULT ''")
        self.conn.execute('CREATE TABLE IF NOT EXISTS photo_identity_rechecks (url TEXT PRIMARY KEY)')
        # Unresolved outbox rows wait here instead of being re-read every minute.
        self.conn.execute('''CREATE TABLE IF NOT EXISTS pending_retry (
            url TEXT PRIMARY KEY, attempts INTEGER NOT NULL, next_attempt REAL NOT NULL)''')
        # Upgrade existing alert records without resetting dedup history.
        for listing_id, url, at in self.conn.execute("SELECT id, url, alerted_at FROM alerts"):
            if url:
                prior = self.conn.execute("SELECT auction_end FROM delivered_urls WHERE listing_id=? ORDER BY delivered_at DESC LIMIT 1",
                                          (listing_id,)).fetchone()
                self.conn.execute("INSERT OR IGNORE INTO delivered_urls (url, listing_id, delivered_at,auction_end) VALUES (?, ?, ?, ?)",
                                  (delivery_url(url), listing_id, at, prior[0] if prior else ""))
        self.conn.commit()

    # --- dedup ---------------------------------------------------------------
    def is_seen(self, listing_id: str) -> bool:
        cur = self.conn.execute("SELECT 1 FROM seen_listings WHERE id = ?", (listing_id,))
        return cur.fetchone() is not None

    def mark_seen(self, listing_id: str, listing: dict):
        try:
            self.conn.execute(
                """INSERT OR IGNORE INTO seen_listings
                   (id, platform, title, price, location, url, data, first_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    listing_id,
                    listing.get("platform", ""),
                    listing.get("title", ""),
                    listing.get("price", ""),
                    listing.get("location", ""),
                    listing.get("url", ""),
                    json.dumps(listing, ensure_ascii=False, default=str),
                    datetime.utcnow().isoformat(),
                ),
            )
            self.conn.commit()
        except Exception as e:
            log.error(f"DB insert error: {e}")

    # --- activity --------------------------------------------------------------
    def touch_active(self, listing: dict) -> None:
        now = datetime.utcnow().isoformat()
        try:
            self.conn.execute("""
                INSERT INTO listing_activity (id, platform, title, price, url, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET price = excluded.price, last_seen = excluded.last_seen
            """, (listing.get("id", ""), listing.get("platform", ""), listing.get("title", ""),
                  listing.get("price", ""), listing.get("url", ""), now, now))
            self.conn.commit()
        except Exception as e:
            log.warning(f"activity update error: {e}")

    def active_listings(self, days: int = 3) -> list:
        since = (datetime.utcnow() - timedelta(days=days)).isoformat()
        try:
            rows = self.conn.execute("""
                SELECT id, platform, title, price, url, first_seen, last_seen FROM listing_activity
                WHERE last_seen >= ? ORDER BY last_seen DESC
            """, (since,)).fetchall()
        except Exception as e:
            log.warning(f"active listings error: {e}")
            return []
        result = [dict(zip(("id", "platform", "title", "price", "url", "first_seen", "last_seen"), r)) for r in rows]
        from filters import classify
        for listing in result:
            stored = self.conn.execute("SELECT data FROM seen_listings WHERE id = ?", (listing['id'],)).fetchone()
            if stored and stored[0]:
                listing['description'] = json.loads(stored[0]).get('description', '')
        from listing_feedback import active_ended,active_holds,offer_key
        closed=set(active_ended(self.conn))|set(active_holds(self.conn))
        return [listing for listing in result if offer_key(listing.get('url','')) not in closed and not classify(listing)]

    def gone_since(self, days_active: int = 3, days_gone: int = 14) -> list:
        """Listings that were active recently but have not been seen for `days_active`
        days (probably sold). Used by the weekly digest."""
        now = datetime.utcnow()
        try:
            rows = self.conn.execute("""
                SELECT platform, title, price, url, last_seen FROM listing_activity
                WHERE last_seen < ? AND last_seen >= ? ORDER BY last_seen DESC
            """, ((now - timedelta(days=days_active)).isoformat(),
                  (now - timedelta(days=days_gone)).isoformat())).fetchall()
        except Exception as e:
            log.warning(f"gone listings error: {e}")
            return []
        from filters import classify
        result = [dict(zip(("platform", "title", "price", "url", "last_seen"), r)) for r in rows]
        from listing_feedback import active_ended,active_holds,offer_key
        closed=set(active_ended(self.conn))|set(active_holds(self.conn))
        return [listing for listing in result if offer_key(listing.get('url','')) not in closed and not classify(listing)]

    # --- alerts ------------------------------------------------------------------
    def record_alert(self, listing: dict, price_usd) -> None:
        try:
            self.conn.execute("""
                INSERT OR REPLACE INTO alerts (id, platform, title, price_usd, url, alerted_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (listing.get("id", ""), listing.get("platform", ""), listing.get("title", ""),
                  price_usd, listing.get("url", ""), datetime.utcnow().isoformat()))
            self.conn.commit()
            url = canonical_url(listing.get("url", ""))
            self.conn.execute("INSERT OR REPLACE INTO delivered_urls (url, listing_id, delivered_at, auction_end) VALUES (?, ?, ?, ?)",
                              (delivery_url(listing.get('url', '')), listing.get("id", ""), datetime.utcnow().isoformat(), listing.get("auction_end", "")))
            self.conn.execute("DELETE FROM photo_identity_rechecks WHERE url=?", (delivery_url(listing.get("url","")),))
            self.conn.execute("DELETE FROM pending_alerts WHERE url = ?", (url,))
            self.conn.execute("DELETE FROM pending_retry WHERE url = ?", (url,))
            self.conn.commit()
        except Exception as e:
            log.warning(f"alert record error: {e}")

    def was_alerted(self, listing_id: str) -> bool:
        try:
            return self.conn.execute("SELECT 1 FROM alerts WHERE id = ?", (listing_id,)).fetchone() is not None
        except Exception as e:
            log.warning(f"alerted lookup error: {e}")
            return False

    def awaiting_photo_identity(self, url):
        return bool(self.conn.execute('SELECT 1 FROM photo_identity_rechecks WHERE url=?',
                                      (delivery_url(url),)).fetchone())

    def was_url_alerted(self, url: str, auction_end: str = "") -> bool:
        canonical = delivery_url(url)
        row = self.conn.execute("SELECT auction_end,delivered_at FROM delivered_urls WHERE url = ?", (canonical,)).fetchone()
        if self.awaiting_photo_identity(url):
            return False
        if row and reverb_reopening_after(canonical,row[1],self.conn):
            return False
        if not row:
            from facebook_discovery import item_id
            identifier = item_id(url)
            if identifier:
                # Old ledgers can have only a localized/mobile URL and no alerts row.
                for host in ('facebook.com', 'm.facebook.com', 'web.facebook.com'):
                    prefix = f'https://{host}/marketplace/item/{identifier}'
                    aliases = self.conn.execute('SELECT url,auction_end FROM delivered_urls WHERE url>=? AND url<?',
                                                (prefix, prefix + '@'))
                    if any(item_id(old) == identifier and not (auction_end and end and end != auction_end)
                           for old, end in aliases):
                        return True
                return False
            # Marketplace emails can use a different slug for the same permanent
            # item ID. Keep historical keys and restrict alias lookups to this host.
            from native_mail import item_key
            target = item_key(canonical)
            if target:
                parts = urlsplit(canonical)
                hosts = (("kleinanzeigen.de", "m.kleinanzeigen.de") if target[0] == "Kleinanzeigen"
                         else (parts.netloc,))
                for host in hosts:
                    prefix = "https://" + host
                    aliases = self.conn.execute("SELECT url,auction_end FROM delivered_urls WHERE url>=? AND url<?",
                                                (prefix + "/", prefix + "0"))
                    if any(item_key(previous) == target and not (auction_end and end and end != auction_end)
                           for previous, end in aliases):
                        return True
        if not row:
            return False
        # The same asset URL can be used for a fresh auction. Allow a new alert
        # when both verified deadlines exist and differ; no arbitrary title reset.
        return not (auction_end and row[0] and auction_end != row[0])

    def enqueue(self, listing: dict) -> None:
        self.conn.execute("""INSERT INTO pending_alerts VALUES (?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET payload = excluded.payload""",
            (canonical_url(listing.get("url", "")), json.dumps(listing, ensure_ascii=False, default=str), datetime.utcnow().isoformat()))
        self.conn.commit()

    def _pending_rows(self, selection: str, key: str, limit: int, due: bool) -> list:
        """Least recently deferred first: a stuck offer cannot fill the batch."""
        from source_review import bind
        bind(self.conn,include_ended=True)
        rows = self.conn.execute(f"""SELECT p.url,p.payload FROM pending_alerts p
            LEFT JOIN pending_retry r ON r.url=p.url
            WHERE {selection} AND NOT source_review_held({key}) AND (? OR coalesce(r.next_attempt,0)<=?)
            ORDER BY coalesce(r.next_attempt,0), p.queued_at LIMIT ?""", (not due, time.time(), limit)).fetchall()
        result = []
        for url, payload in rows:
            try:
                result.append(json.loads(payload))
            except ValueError:
                log.error("Unreadable outbox payload deferred: %s", url)
                self._defer(url)
        return result

    def pending(self, limit: int = 30, *, due: bool = False) -> list:
        return self._pending_rows("p.url NOT LIKE 'drop:%'", "p.url", limit, due)

    def _defer(self, key: str) -> None:
        """2, 4, 8 ... 60 minutes. The offer itself is never removed."""
        row = self.conn.execute("SELECT attempts FROM pending_retry WHERE url=?", (key,)).fetchone()
        attempts = (row[0] if row else 0) + 1
        self.conn.execute("INSERT OR REPLACE INTO pending_retry VALUES (?,?,?)",
                          (key, attempts, time.time() + min(3600, 60 * 2 ** min(attempts, 6))))
        self.conn.commit()

    def defer_pending(self, url: str, *, drop: bool = False) -> None:
        self._defer(("drop:" if drop else "") + canonical_url(url))

    def enqueue_price_drop(self, listing: dict, info: dict) -> None:
        self.conn.execute("INSERT OR REPLACE INTO pending_alerts VALUES (?, ?, ?)",
            ("drop:" + canonical_url(listing.get("url", "")),
             json.dumps({"listing": listing, "info": info}, ensure_ascii=False, default=str), datetime.utcnow().isoformat()))
        self.conn.commit()

    def pending_price_drops(self, limit: int = 30, *, due: bool = False) -> list:
        data = self._pending_rows("p.url LIKE 'drop:%'", "substr(p.url,6)", limit, due)
        return [(entry["listing"], entry["info"]) for entry in data]

    def finish_price_drop(self, url: str) -> None:
        self._remove_pending("drop:" + canonical_url(url))

    def discard_pending(self, url: str) -> None:
        self._remove_pending(canonical_url(url))

    def _remove_pending(self, key: str) -> None:
        self.conn.execute("DELETE FROM pending_alerts WHERE url = ?", (key,))
        self.conn.execute("DELETE FROM pending_retry WHERE url = ?", (key,))
        self.conn.commit()

    def recent_alerts(self, days: int = 60) -> list:
        since = (datetime.utcnow() - timedelta(days=days)).isoformat()
        try:
            rows = self.conn.execute(
                "SELECT id, platform, title, price_usd, url FROM alerts WHERE alerted_at >= ?", (since,)
            ).fetchall()
        except Exception as e:
            log.warning(f"recent alerts error: {e}")
            return []
        return [dict(zip(("id", "platform", "title", "price_usd", "url"), r)) for r in rows]

    # --- liveness cache ------------------------------------------------------------
    def dead_recently(self, listing_id: str, ttl_days: int = 7, *, url: str = '') -> bool:
        try:
            row = self.conn.execute("SELECT checked_at,reason FROM liveness_cache WHERE id = ?", (listing_id,)).fetchone()
        except Exception as e:
            log.warning(f"liveness cache read error: {e}")
            return False
        if not row:
            return False
        if (row[1] or '').casefold() == "marker 'this ad is no longer available'" and isinstance(url, str):
            from native_mail import item_key
            key = item_key(url)
            if key and key[0] == 'Kijiji':
                # Legacy verdict came from the site's message dictionary.
                # Keep the record and permit a current primary recheck.
                return False
        try:
            return datetime.utcnow() - datetime.fromisoformat(row[0]) < timedelta(days=ttl_days)
        except ValueError:
            return False

    def mark_dead(self, listing_id: str, reason: str) -> None:
        try:
            self.conn.execute("INSERT OR REPLACE INTO liveness_cache VALUES (?, ?, ?)",
                              (listing_id, reason[:120], datetime.utcnow().isoformat()))
            self.conn.commit()
        except Exception as e:
            log.warning(f"liveness cache write error: {e}")

    def close(self):
        self.conn.close()
