"""Durable detail work, using expiring claims on the existing SQLite volume.

The queue pattern follows Crawlee's pending/handled request model. A cap limits
work per cycle, without discarding candidates when an index stops returning them.
"""
import hashlib
import json
import time
from database import canonical_url, connect
from source_policy import is_disabled_source


class DiscoveryQueue:
    def __init__(self, namespace: str):
        self.namespace = namespace
        self.conn = connect()
        self.ensure_schema(self.conn)
        self.conn.commit()

    @staticmethod
    def ensure_schema(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS discovery_queue (
            namespace TEXT, key TEXT, payload TEXT NOT NULL, fingerprint TEXT,
            priority INTEGER, created REAL, next_attempt REAL, attempts INTEGER DEFAULT 0,
            PRIMARY KEY(namespace,key))""")
        conn.execute("CREATE INDEX IF NOT EXISTS discovery_queue_due ON discovery_queue(namespace,next_attempt)")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.conn.close()

    def put(self, items: list) -> None:
        from visual_queries import round_number
        if self.namespace.startswith('search:') and round_number.get() is not None:
            from visual_search import candidate, QUEUE
            visual = [item for item in items if candidate(item)]
            self.stage(self.conn,QUEUE,visual)
            from filters import classify
            items = [item for item in items if not classify(item)]
        self.stage(self.conn, self.namespace, items)
        self.conn.commit()

    @staticmethod
    def stage(conn, namespace, items):
        now = time.time()
        if namespace.startswith('search:'):
            from visual_search import candidate, QUEUE
            visual = [item for item in items if candidate(item)]
            if visual:
                DiscoveryQueue.stage(conn,QUEUE,visual)
        rows = []
        for item in items:
            if is_disabled_source(item["url"]):
                continue
            key = canonical_url(item["url"])
            fingerprint = hashlib.sha256(json.dumps(
                [item.get(k) for k in ("title", "description", "price", "auction_end", "assetAuctionEndDateUtc")]
                + ([item.get('_native_photos'),item.get('_primary_photos'),item.get('image_url')] if namespace == 'visual:instrument' else []),
                sort_keys=True).encode()).hexdigest()
            rows.append((namespace, key, json.dumps(item), fingerprint,
                         item.get("_discovery_priority", 1), now, now))
        conn.executemany("""INSERT INTO discovery_queue
            (namespace,key,payload,fingerprint,priority,created,next_attempt) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(namespace,key) DO UPDATE SET payload=excluded.payload,priority=excluded.priority,
            next_attempt=CASE WHEN discovery_queue.fingerprint!=excluded.fingerprint
                THEN min(discovery_queue.next_attempt,excluded.next_attempt) ELSE discovery_queue.next_attempt END,
            fingerprint=excluded.fingerprint""", rows)

    def claim(self, limit: int, now: float = None) -> list:
        now = time.time() if now is None else now
        from source_review import bind
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if self.namespace.startswith('search:'):
                # Older web/native payloads can outlive their search-index entry.
                # Re-rank their due work without rediscovery or changing leases,
                # attempts, fairness, existing higher priorities or cost guards.
                from native_candidates import detail_priority
                def candidate_rank(payload, previous):
                    try:
                        item = json.loads(payload)
                        return min(previous, detail_priority(item))
                    except (ValueError,TypeError,AttributeError):
                        return previous
                self.conn.create_function('candidate_detail_rank',2,candidate_rank)
                self.conn.execute('''UPDATE discovery_queue SET priority=candidate_detail_rank(payload,priority)
                    WHERE namespace=? AND next_attempt<=? AND priority>0 AND priority<3
                    AND priority>candidate_detail_rank(payload,priority)''',(self.namespace,now))
            # Retire previously queued owner-excluded URLs without deleting
            # their history or consuming the detail slots of remaining sources.
            disabled = [key for (key,) in self.conn.execute(
                "SELECT key FROM discovery_queue WHERE namespace=? AND next_attempt<=?",
                (self.namespace, now)) if is_disabled_source(key)]
            self.conn.executemany("UPDATE discovery_queue SET next_attempt=? WHERE namespace=? AND key=?",
                                  [(253402300799, self.namespace, key) for key in disabled])
            # Retain quarantined work without consuming other sources' claims.
            bind(self.conn)
            self.conn.execute("""UPDATE discovery_queue SET next_attempt=?
                WHERE namespace=? AND next_attempt<=? AND owner_review_held(key)""",
                (now+3600,self.namespace,now))
            oldest = max(1, limit // 4) if limit > 0 else 0
            rows = self.conn.execute("""SELECT key,payload FROM discovery_queue
                WHERE namespace=? AND next_attempt<=? ORDER BY next_attempt,created LIMIT ?""",
                (self.namespace, now, oldest)).fetchall()
            keys = {row[0] for row in rows}
            if self.namespace.startswith('search:') and limit >= 4:
                # Artist biographies and catalog pages can also have the highest
                # preference rank. Give concrete, untried offers a first read.
                from native_candidates import first_offer_check
                from offer_verifier import saved_indexed_closed_reason
                has_events = self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='candidate_events'").fetchone()
                first_reads = self.conn.execute("""SELECT key,payload FROM discovery_queue
                    WHERE namespace=? AND next_attempt<=? AND attempts=0 AND priority IN (0,1)
                    ORDER BY priority,next_attempt,created,key""", (self.namespace, now))
                reserved = limit // 4
                for key, payload in first_reads:
                    if key in keys:
                        continue
                    try:
                        item = json.loads(payload)
                    except (ValueError, TypeError):
                        continue
                    if not first_offer_check(item) or saved_indexed_closed_reason(item, self.conn):
                        continue
                    if has_events and self.conn.execute("""SELECT 1 FROM candidate_events
                        WHERE url=? AND stage IN ('live','dead','non_sale','delivered') LIMIT 1""",(key,)).fetchone():
                        continue
                    rows.append((key, payload))
                    keys.add(key)
                    reserved -= 1
                    if not reserved:
                        break
            other = self.conn.execute("""SELECT key,payload FROM discovery_queue
                WHERE namespace=? AND next_attempt<=? ORDER BY priority,next_attempt,created LIMIT ?""",
                (self.namespace, now, limit)).fetchall()
            rows += [row for row in other if row[0] not in keys][:max(0, limit - len(rows))]
            self.conn.executemany("""UPDATE discovery_queue SET next_attempt=?,attempts=attempts+1
                WHERE namespace=? AND key=?""", [(now + 1200, self.namespace, row[0]) for row in rows])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return [json.loads(row[1]) for row in rows]

    def finish(self, item: dict, delay: int) -> None:
        self.conn.execute("UPDATE discovery_queue SET next_attempt=? WHERE namespace=? AND key=?",
                          (time.time() + delay, self.namespace, canonical_url(item["url"])))
        self.conn.commit()

    def due_count(self) -> int:
        return self.conn.execute("SELECT count(*) FROM discovery_queue WHERE namespace=? AND next_attempt<=?",
                                 (self.namespace, time.time())).fetchone()[0]


def stage(namespace: str, items: list, limit: int) -> tuple:
    with DiscoveryQueue(namespace) as queue:
        queue.put(items)
        selected = queue.claim(limit)
        return selected, queue.due_count()


def complete(namespace: str, item: dict, delay: int) -> None:
    with DiscoveryQueue(namespace) as queue:
        queue.finish(item, delay)
