"""Reconcile only authenticated terminal-run costs; uncertain caps stay reserved."""
import math
import logging
import re
import time
from datetime import datetime, timezone
from decimal import Decimal

import httpx

from database import connect
from config import Config

TERMINAL = {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}
RECHECK_SECONDS = 6 * 3600
log = logging.getLogger(__name__)


def ensure_table(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS apify_costs (
        run_id TEXT PRIMARY KEY, cost INTEGER NOT NULL, status TEXT, checked REAL)""")
    conn.execute('''CREATE TABLE IF NOT EXISTS apify_cost_changes (
        run_id TEXT PRIMARY KEY, changed REAL NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS apify_cost_probes (
        run_id TEXT PRIMARY KEY, attempted REAL NOT NULL)''')
    # Apify can return a terminal zero minutes before it posts the actual bill.
    conn.execute(f'''CREATE VIEW IF NOT EXISTS apify_verified_costs AS
        SELECT c.* FROM apify_costs c LEFT JOIN apify_cost_changes d USING(run_id)
        WHERE c.cost>0 OR (c.cost=0 AND c.checked-d.changed>={RECHECK_SECONDS})''')


def spent_micro(conn, period: str, phase: str = None) -> int:
    query = """SELECT coalesce(sum(coalesce(c.cost,j.cap)),0)
        FROM apify_jobs j LEFT JOIN apify_verified_costs c ON c.run_id=j.run_id
        WHERE j.period=?"""
    if phase is None:
        return conn.execute(query, (period,)).fetchone()[0]
    return conn.execute(query + ' AND j.phase=?', (period, phase)).fetchone()[0]


def unmetered_micro(conn, sampled_before: float) -> int:
    """Potential cost outside a known account snapshot, never a second read.

    Unknown jobs retain their entire cap. A newly learned or increased terminal
    cost also stays protected; refreshing the same metadata does not create a
    new monetary event. Legacy rows fall back to their last known check time.
    """
    return conn.execute('''SELECT coalesce(sum(coalesce(c.cost,j.cap)),0)
        FROM apify_jobs j LEFT JOIN apify_verified_costs c ON c.run_id=j.run_id
        LEFT JOIN apify_cost_changes d ON d.run_id=c.run_id
        WHERE j.created>=? OR c.run_id IS NULL OR coalesce(d.changed,c.checked,?)>=?''',
        (sampled_before,sampled_before,sampled_before)).fetchone()[0]


def settle(run_id: str, data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    if 'id' in data and (not isinstance(data['id'],str) or data['id']!=run_id):
        return False
    cost = data.get("usageTotalUsd")
    if (data.get("status") not in TERMINAL or not re.fullmatch(r"[A-Za-z0-9]+", run_id)
            or isinstance(cost, bool) or not isinstance(cost, (int, float))
            or not math.isfinite(cost) or cost < 0):
        return False
    micros = int((Decimal(str(cost)) * 1_000_000).to_integral_value(rounding='ROUND_CEILING'))
    pending_events = False
    if micros == 0:
        charged = data.get('chargedEventCounts', {})
        accounted = data.get('accountedChargedEventCounts', {})
        if not all(isinstance(events, dict) and all(type(n) is int and n >= 0 for n in events.values())
                   for events in (charged, accounted)):
            return False
        pending_events = any(accounted.get(event, 0) < count for event, count in charged.items())
    conn = connect()
    try:
        ensure_table(conn)
        conn.execute('BEGIN IMMEDIATE')
        old=conn.execute('SELECT cost,checked FROM apify_costs WHERE run_id=?',(run_id,)).fetchone()
        checked=time.time()
        if pending_events:
            # Newly posted events can contradict a previously stable zero.
            conn.execute('UPDATE apify_costs SET checked=NULL WHERE run_id=? AND cost=0', (run_id,))
            conn.commit()
            return False
        if not old or micros>old[0] or old == (0, None):
            conn.execute('''INSERT INTO apify_cost_changes VALUES (?,?) ON CONFLICT(run_id)
                DO UPDATE SET changed=max(apify_cost_changes.changed,excluded.changed)''',(run_id,checked))
        else:
            # Conservative one-time migration. A later unchanged read cannot
            # move an existing monetary timestamp to after the account meter.
            previous=old[1]
            if not isinstance(previous,(int,float)) or not math.isfinite(previous):
                previous=checked
            conn.execute('INSERT OR IGNORE INTO apify_cost_changes VALUES (?,?)',(run_id,previous))
        conn.execute("""INSERT INTO apify_costs VALUES (?,?,?,?) ON CONFLICT(run_id)
            DO UPDATE SET cost=max(apify_costs.cost,excluded.cost),status=excluded.status,checked=excluded.checked""",
                     (run_id, micros, data['status'], checked))
        verified = bool(conn.execute('SELECT 1 FROM apify_verified_costs WHERE run_id=?', (run_id,)).fetchone())
        conn.commit()
    finally:
        conn.close()
    return verified


async def reconcile(client, limit: int = 8) -> int:
    """Meter old finished runs using GETs; never launches or retries an Actor."""
    conn = connect()
    try:
        ensure_table(conn)
        count = 0
        for _ in range(max(0, min(limit, 100))):
            now = time.time()
            period = datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m')
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("""SELECT j.run_id FROM apify_jobs j
                LEFT JOIN apify_verified_costs c ON c.run_id=j.run_id
                LEFT JOIN apify_cost_probes p ON p.run_id=j.run_id
                WHERE j.done=1 AND (j.period=? OR j.created>=?)
                  AND length(j.run_id)>0 AND j.run_id NOT GLOB '*[^A-Za-z0-9]*'
                  AND (c.checked IS NULL OR c.checked<=?)
                  AND (p.attempted IS NULL OR p.attempted<=?)
                ORDER BY max(coalesce(p.attempted,0),coalesce(c.checked,0)),j.created DESC,j.id LIMIT 1""",
                (period, now-31*86400, now-RECHECK_SECONDS, now-RECHECK_SECONDS)).fetchone()
            if not row:
                conn.rollback()
                break
            run_id = row[0]
            conn.execute('INSERT OR REPLACE INTO apify_cost_probes VALUES (?,?)', (run_id, now))
            conn.commit()
            try:
                response = await client.get('https://api.apify.com/v2/actor-runs/' + run_id,
                                            headers={'Authorization': 'Bearer ' + Config.APIFY_TOKEN})
            except httpx.RequestError as exc:
                log.warning('Apify cost probe deferred (%s)', type(exc).__name__)
                break
            if response.status_code in (401, 403, 429):
                break
            if response.status_code == 200:
                try:
                    body = response.json()
                except ValueError:
                    continue
                if isinstance(body, dict):
                    count += int(settle(run_id, body.get('data', {})))
        return count
    finally:
        conn.close()
