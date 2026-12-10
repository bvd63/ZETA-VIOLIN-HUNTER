"""Durable, explicit Telegram acknowledgements, independent of search quotas.

Telegram Bot API has no message-read receipt. Only a button press acknowledges
an alert. Old delivery history is deliberately not imported as unread.
"""

import hashlib
import logging
import time
from database import canonical_url, connect, delivery_url
from config import Config

OPEN_ALERT = 'NOT EXISTS (SELECT 1 FROM operator_alert_closures c WHERE c.receipt_id=alert_receipts.id)'


PHOTO_HEADING = '⚠️🎻 <b>CANDIDAT ZETA DIN FOTOGRAFII — MARCĂ DE VERIFICAT</b>'
PHOTO_CLOSURE = 'unconfirmed instrument identity withdrawn'


def legacy_identity_alert(text):
    return int(text.startswith((PHOTO_HEADING,'⚠️🎻 <b>CANDIDAT ZETA — MARCĂ DE VERIFICAT</b>'))
               or (text.startswith('⚠️🎻 <b>CANDIDAT ZETA — PREȚ REDUS</b>') and 'Marcă declarată în anunț:' in text))



class AlertReceipts:
    def __init__(self):
        self.conn = connect()
        self.conn.execute("""CREATE TABLE IF NOT EXISTS alert_receipts (
            id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, url TEXT NOT NULL,
            text TEXT NOT NULL, created_at REAL NOT NULL,
            delivered_at REAL, acknowledged_at REAL, next_reminder REAL,
            reminder_count INTEGER NOT NULL DEFAULT 0, message_id INTEGER
        )""")
        self.conn.execute('''CREATE TABLE IF NOT EXISTS operator_alert_closures (
            receipt_id TEXT PRIMARY KEY,reason TEXT NOT NULL,closed_at REAL NOT NULL)''')
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(alert_receipts)")}
        for name, kind in (("push_receipt", "TEXT"), ("push_expires", "REAL"),
                           ("push_next_attempt", "REAL"), ("push_closed", "REAL"),
                           ("push_attempts", "INTEGER NOT NULL DEFAULT 0")):
            if name not in columns:
                self.conn.execute(f"ALTER TABLE alert_receipts ADD COLUMN {name} {kind}")
        self.conn.execute('''CREATE TABLE IF NOT EXISTS alert_feedback (
            receipt_id TEXT PRIMARY KEY, label TEXT NOT NULL, updated_at REAL NOT NULL)''')
        self.conn.execute('''CREATE TABLE IF NOT EXISTS alert_feedback_history (
            id INTEGER PRIMARY KEY, receipt_id TEXT NOT NULL, label TEXT NOT NULL,
            previous_label TEXT, updated_at REAL NOT NULL, url TEXT NOT NULL, alert_text TEXT NOT NULL)''')
        self.conn.commit()

    def retire_photo_alerts(self):
        """Close legacy photo-only alarms before the scheduler starts. Preserve history."""
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            self.conn.execute('CREATE TABLE IF NOT EXISTS photo_identity_rechecks (url TEXT PRIMARY KEY)')
            self.conn.create_function('legacy_identity_alert', 1, legacy_identity_alert, deterministic=True)
            rows = self.conn.execute(f"""SELECT id,url,text,delivered_at FROM alert_receipts
                WHERE legacy_identity_alert(text) AND {OPEN_ALERT}""").fetchall()
            self.conn.create_function('delivery_key', 1, delivery_url, deterministic=True)
            now = time.time()
            for rid, url, text, delivered in rows:
                self.conn.execute('INSERT INTO operator_alert_closures VALUES (?,?,?)',
                                  (rid, PHOTO_CLOSURE, now))
                self.conn.execute('UPDATE alert_receipts SET next_reminder=NULL,push_next_attempt=NULL WHERE id=?',(rid,))
                # Keep independent prior deliveries for the same instrument deduplicated.
                if delivered and not self.conn.execute("""SELECT 1 FROM alert_receipts
                    WHERE delivery_key(url)=? AND delivered_at IS NOT NULL AND NOT legacy_identity_alert(text) LIMIT 1""",
                    (delivery_url(url),)).fetchone():
                    self.conn.execute('INSERT OR IGNORE INTO photo_identity_rechecks VALUES (?)',(delivery_url(url),))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        for rid, _, text, delivered in rows:
            title = text.splitlines()[1:2]
            logging.getLogger(__name__).info('Unconfirmed alert retired id=%s delivered=%s reason=%s title=%s',
                    rid, bool(delivered), 'photo' if text.startswith(PHOTO_HEADING) else 'brand conflict', title[0][:240] if title else '')
        return len(rows)

    def feedback(self, receipt_id: str, chat_id: str, label: str) -> bool:
        """Owner correction, separate from identity rules and explicit reading."""
        if label not in ('not_violin', 'ended', 'fake', 'clear_fake'):
            return False
        from listing_feedback import offer_key
        now = time.time()
        self.conn.create_function('feedback_offer_key', 1, offer_key, deterministic=True)
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            row = self.conn.execute('SELECT url,text FROM alert_receipts WHERE id=? AND chat_id=?',
                                    (receipt_id,str(chat_id))).fetchone()
            if not row:
                self.conn.rollback()
                return False
            url, text = row
            previous = self.conn.execute('SELECT label FROM alert_feedback WHERE receipt_id=?',(receipt_id,)).fetchone()
            if label == 'clear_fake':
                # Undo the exact offer, including any price-drop receipts for it.
                # Existing acknowledgements stay; old alarms are never restarted.
                targets = self.conn.execute('''SELECT r.id,r.url,r.text FROM alert_receipts r
                    JOIN alert_feedback f ON f.receipt_id=r.id WHERE r.chat_id=? AND f.label='fake'
                    AND feedback_offer_key(r.url)=?''',(str(chat_id),offer_key(url))).fetchall() if offer_key(url) else []
                for target, target_url, target_text in targets:
                    old = self.conn.execute('''SELECT previous_label FROM alert_feedback_history
                        WHERE receipt_id=? AND label='fake' ORDER BY id DESC LIMIT 1''',(target,)).fetchone()
                    if old and old[0] in ('not_violin','ended'):
                        self.conn.execute('INSERT OR REPLACE INTO alert_feedback VALUES (?,?,?)',(target,old[0],now))
                    else:
                        self.conn.execute('DELETE FROM alert_feedback WHERE receipt_id=?',(target,))
                    self.conn.execute('INSERT INTO alert_feedback_history(receipt_id,label,previous_label,updated_at,url,alert_text) VALUES (?,?,?,?,?,?)',
                                      (target,label,'fake',now,target_url,target_text))
            else:
                from listing_feedback import ended_reason
                renewed_ended = label=='ended' and previous and previous[0]=='ended' and not ended_reason(url,self.conn)
                if not previous or previous[0] != label or renewed_ended:
                    self.conn.execute('INSERT INTO alert_feedback_history(receipt_id,label,previous_label,updated_at,url,alert_text) VALUES (?,?,?,?,?,?)',
                                      (receipt_id,label,previous[0] if previous else None,now,url,text))
                    self.conn.execute('INSERT OR REPLACE INTO alert_feedback VALUES (?,?,?)',(receipt_id,label,now))
                if label in ('fake','ended','not_violin') and offer_key(url):
                    self.conn.execute('''UPDATE alert_receipts SET next_reminder=NULL,push_next_attempt=NULL
                        WHERE chat_id=? AND feedback_offer_key(url)=?''',(str(chat_id),offer_key(url)))
                    # Sibling price-drop alarms may already be active remotely.
                    # Close them durably without inventing acknowledgement or
                    # changing the parent's real owner-feedback record.
                    self.conn.execute('''INSERT OR IGNORE INTO operator_alert_closures
                        SELECT id,?,? FROM alert_receipts WHERE chat_id=? AND id!=?
                        AND feedback_offer_key(url)=?''',
                        ('owner marked same offer '+label+'; reading not claimed',now,str(chat_id),receipt_id,offer_key(url)))
            self.conn.execute('''UPDATE alert_receipts SET acknowledged_at=coalesce(acknowledged_at,?),
                next_reminder=NULL,push_next_attempt=NULL WHERE id=? AND chat_id=?''',(now,receipt_id,str(chat_id)))
            self.conn.commit()
            return True
        except Exception:
            self.conn.rollback()
            raise

    def feedback_state(self, receipt_id: str, chat_id: str) -> dict:
        from listing_feedback import active_holds, hold_reason
        row = self.conn.execute('SELECT url,acknowledged_at FROM alert_receipts WHERE id=? AND chat_id=?',
                                (receipt_id,str(chat_id))).fetchone()
        if not row:
            return {}
        return {'url':row[0], 'acknowledged':row[1] is not None,
                'fake':hold_reason(row[0],active_holds(self.conn)).startswith('FAKE')}

    def prepare(self, chat_id: str, listing: dict, text: str, event: str = "new") -> str:
        from facebook_discovery import item_id
        url = listing.get('url', '')
        def receipt_key(address):
            identity = "|".join((str(chat_id), address, str(listing.get("auction_end", "")), event))
            return hashlib.sha256(identity.encode()).hexdigest()[:24]
        receipt_id = receipt_key(delivery_url(url))
        identifier = item_id(url)
        if identifier:
            # Buttons, acknowledgements and outstanding Pushover receipts refer
            # to the original key. Reuse it when a legacy URL matches this event.
            previous = self.conn.execute('''SELECT id,url FROM alert_receipts
                WHERE chat_id=? AND instr(url,?)>0 ORDER BY delivered_at IS NULL, created_at''',
                (str(chat_id), '/marketplace/item/' + identifier))
            for old_id, old_url in previous:
                if item_id(old_url) == identifier and old_id in (receipt_id, receipt_key(canonical_url(old_url))):
                    receipt_id = old_id
                    break
        if self.conn.execute('SELECT 1 FROM operator_alert_closures WHERE receipt_id=? AND reason=?',
                             (receipt_id,PHOTO_CLOSURE)).fetchone():
            receipt_id = hashlib.sha256((receipt_id + '|verified-identity').encode()).hexdigest()[:24]
        now = time.time()
        self.conn.execute("""INSERT INTO alert_receipts (id,chat_id,url,text,created_at,push_next_attempt)
            VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET text=excluded.text""",
            (receipt_id, str(chat_id), listing.get("url", ""), text, now,
             now + Config.PUSHOVER_DELAY_MINUTES * 60))
        self.conn.commit()
        return receipt_id

    def delivered(self, receipt_id: str, message_id: int = None, now: float = None) -> None:
        from source_review import bind
        bind(self.conn,include_ended=True)
        now = time.time() if now is None else now
        self.conn.execute(f"""UPDATE alert_receipts SET
            delivered_at=coalesce(delivered_at,?), message_id=?,
            next_reminder=CASE WHEN delivered_at IS NULL AND acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT owner_review_held(url)
                THEN ? ELSE next_reminder END WHERE id=?""",
            (now, message_id, now + Config.ALERT_FIRST_REMINDER_MINUTES * 60, receipt_id))
        self.conn.commit()

    def was_delivered(self, receipt_id: str) -> bool:
        return self.conn.execute('SELECT 1 FROM alert_receipts WHERE id=? AND delivered_at IS NOT NULL',
                                 (receipt_id,)).fetchone() is not None

    def acknowledge(self, receipt_id: str, chat_id: str) -> bool:
        cur = self.conn.execute("""UPDATE alert_receipts SET acknowledged_at=coalesce(acknowledged_at,?),
            next_reminder=NULL, push_next_attempt=NULL WHERE id=? AND chat_id=?""", (time.time(), receipt_id, str(chat_id)))
        self.conn.commit()
        return cur.rowcount > 0

    def close_technically(self, receipt_id: str, chat_id: str, reason: str) -> bool:
        """Stop an erroneous alert without pretending the owner read it.

        Remote/late Pushover sends remain recorded and are cancelled by tick.
        This never changes identity filters, seen history or other alerts.
        """
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            if not reason or not self.conn.execute('SELECT 1 FROM alert_receipts WHERE id=? AND chat_id=?',
                                                   (receipt_id,str(chat_id))).fetchone():
                self.conn.rollback()
                return False
            self.conn.execute('INSERT OR REPLACE INTO operator_alert_closures VALUES (?,?,?)',
                              (receipt_id,reason[:500],time.time()))
            self.conn.execute('UPDATE alert_receipts SET next_reminder=NULL,push_next_attempt=NULL WHERE id=?',
                              (receipt_id,))
            self.conn.commit()
            return True
        except Exception:
            self.conn.rollback()
            raise

    def is_pending(self, receipt_id: str) -> bool:
        from source_review import hold_reason
        from listing_feedback import ended_reason
        row = self.conn.execute(f"SELECT url FROM alert_receipts WHERE id=? AND acknowledged_at IS NULL AND {OPEN_ALERT}",
                                (receipt_id,)).fetchone()
        from source_review import market_hold
        return (row is not None and not hold_reason(row[0]) and not ended_reason(row[0], self.conn)
                and not market_hold(row[0], self.conn))

    def claim_due(self, chat_id: str, now: float = None, limit: int = 5) -> list:
        """Short persisted lease prevents concurrent/restarted workers duplicating a batch."""
        now = time.time() if now is None else now
        from source_review import bind
        bind(self.conn,include_ended=True)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rows = self.conn.execute(f"""SELECT id,url,text,reminder_count,message_id FROM alert_receipts
                WHERE chat_id=? AND delivered_at IS NOT NULL AND acknowledged_at IS NULL
                AND {OPEN_ALERT} AND NOT source_review_held(url) AND next_reminder<=? ORDER BY next_reminder LIMIT ?""", (str(chat_id), now, limit)).fetchall()
            self.conn.executemany("UPDATE alert_receipts SET next_reminder=? WHERE id=?",
                                   [(now + 120, row[0]) for row in rows])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return [dict(zip(("id", "url", "text", "reminder_count", "message_id"), row)) for row in rows]

    def reminder_result(self, receipt_id: str, success: bool, now: float = None) -> None:
        from source_review import bind
        bind(self.conn,include_ended=True)
        now = time.time() if now is None else now
        # First reminder at 10min; subsequent ones every 30min, until confirmed.
        delay = Config.ALERT_REPEAT_MINUTES * 60 if success else 120
        self.conn.execute(f"""UPDATE alert_receipts SET next_reminder=?,
            reminder_count=reminder_count+? WHERE id=? AND acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT source_review_held(url)""",
            (now + delay, int(success), receipt_id))
        self.conn.commit()

    def pending_count(self, chat_id: str) -> int:
        from source_review import bind
        bind(self.conn,include_ended=True)
        return self.conn.execute(f"""SELECT count(*) FROM alert_receipts WHERE chat_id=?
            AND delivered_at IS NOT NULL AND acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT source_review_held(url)""", (str(chat_id),)).fetchone()[0]

    def push_immediately(self, receipt_id: str) -> None:
        from source_review import bind
        bind(self.conn,include_ended=True)
        self.conn.execute(f"""UPDATE alert_receipts SET push_next_attempt=?
            WHERE id=? AND acknowledged_at IS NULL AND push_receipt IS NULL AND push_attempts=0 AND {OPEN_ALERT} AND NOT source_review_held(url)""", (time.time(), receipt_id))
        self.conn.commit()

    def push_active(self, chat_id: str) -> list:
        from source_review import bind
        bind(self.conn,include_ended=True)
        rows = self.conn.execute(f"""SELECT id,push_receipt,acknowledged_at,push_expires,NOT ({OPEN_ALERT}),source_review_held(url) FROM alert_receipts
            WHERE chat_id=? AND push_attempts>0 AND push_closed IS NULL LIMIT 100""", (str(chat_id),)).fetchall()
        return [dict(zip(("id", "receipt", "acknowledged_at", "expires", "technically_closed", "review_held"), row)) for row in rows]

    def claim_push_due(self, chat_id: str, now: float = None) -> list:
        now = time.time() if now is None else now
        from source_review import bind
        bind(self.conn,include_ended=True)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            rows = self.conn.execute(f"""SELECT id,url,text,push_attempts FROM alert_receipts WHERE chat_id=?
                AND acknowledged_at IS NULL AND push_next_attempt<=?
                AND {OPEN_ALERT} AND NOT source_review_held(url)
                AND (push_receipt IS NULL OR push_closed IS NOT NULL OR push_expires<=?) ORDER BY push_next_attempt LIMIT 5""",
                (str(chat_id), now, now)).fetchall()
            self.conn.executemany("UPDATE alert_receipts SET push_next_attempt=? WHERE id=?",
                                   [(now + 600, row[0]) for row in rows])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return [dict(zip(("id", "url", "text", "attempts"), row)) for row in rows]

    def push_starting(self, receipt_id: str) -> None:
        # The previous alarm was cancelled before replacement. Persist a new,
        # uncertain attempt before POST; an old closed receipt must not mask it.
        self.conn.execute("""UPDATE alert_receipts SET push_attempts=push_attempts+1,
            push_receipt=NULL,push_expires=NULL,push_closed=NULL WHERE id=?""", (receipt_id,))
        self.conn.commit()

    def push_sent(self, receipt_id: str, receipt: str, now: float = None) -> None:
        from source_review import bind
        bind(self.conn,include_ended=True)
        now = time.time() if now is None else now
        expires = now + Config.PUSHOVER_EXPIRE_SECONDS
        # Save even if acknowledgement raced the network request: the next tick
        # must know the receipt so it can cancel the remote alarm.
        self.conn.execute(f"""UPDATE alert_receipts SET push_receipt=?,push_expires=?,push_closed=NULL,
            push_next_attempt=CASE WHEN acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT owner_review_held(url) THEN ? ELSE NULL END WHERE id=?""",
            (receipt, expires, expires, receipt_id))
        self.conn.commit()

    def push_finished(self, receipt_id: str) -> None:
        from source_review import bind
        bind(self.conn, include_ended=True)
        now = time.time()
        # A confirmed cancellation ends this remote Pushover emergency. The
        # due slot stays paused by the market guard until the item reopens.
        self.conn.execute(f"""UPDATE alert_receipts SET push_closed=?, push_next_attempt=CASE
            WHEN acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT owner_review_held(url) AND source_review_held(url) THEN ?
            ELSE push_next_attempt END WHERE id=?""", (now, now, receipt_id))
        self.conn.commit()

    def push_failed(self, receipt_id: str) -> None:
        from source_review import bind
        bind(self.conn,include_ended=True)
        self.conn.execute(f"""UPDATE alert_receipts SET
            push_next_attempt=CASE WHEN acknowledged_at IS NULL AND {OPEN_ALERT} AND NOT owner_review_held(url) THEN ? ELSE NULL END,
            push_closed=CASE WHEN push_attempts>0 AND (acknowledged_at IS NOT NULL OR NOT ({OPEN_ALERT}) OR source_review_held(url))
                THEN NULL ELSE push_closed END WHERE id=?""", (time.time() + 300, receipt_id))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
