"""Turn native saved-search mail into durable primary-page candidates.

The dedicated mailbox is selected read-only. Mail content, prices, sender names
and tracking tokens are never copied into listings, accepted as stock or logged.
"""

import asyncio
import hashlib
import imaplib
import os
import re
import ssl
import time
from email import policy
from email.errors import MessageError
from email.parser import BytesParser
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit, urlunsplit

from candidate_audit import record_candidate
from discovery_queue import DiscoveryQueue
from provider_state import read, write
from scrapers.base import BaseScraper

NAMESPACE = 'search:Native mail'
HEALTH_KEY = 'native_mail:health'
MESSAGE_LIMIT = 8
BYTE_LIMIT = 1024 * 1024
UID_WINDOW = 5000
LINK_LIMIT = 128
# Links are matched against decoded, validated path segments on an exact host.
SEGMENT = r'[\w.-]+'
MARKETS = {
    'willhaben.at': ('Willhaben', rf'/iad/kaufen-und-verkaufen/d/{SEGMENT}-([0-9]+)/?'),
    'kijiji.ca': ('Kijiji', rf'/v-{SEGMENT}/(?:{SEGMENT}/){{0,2}}([0-9]+)/?'),
    'kleinanzeigen.de': ('Kleinanzeigen', rf'/s-anzeige/(?:{SEGMENT}/)?([0-9]+)(?:-[0-9]+-[0-9]+)?/?'),
    'leboncoin.fr': ('Leboncoin', r'/(?:ad/[a-z_]+/([0-9]+)/?|[a-z_]+/([0-9]+)\.htm/?)'),
    'reverb.com': ('Reverb', rf'/(?:[a-z]{{2}}(?:-[a-z]{{2}})?/)?item/([0-9]+)(?:-{SEGMENT})?/?'),
    'subito.it': ('Subito', rf'/{SEGMENT}/{SEGMENT}-([0-9]+)\.htm/?'),
    'ricardo.ch': ('Ricardo', rf'/(?:de|fr|it|en)/a/(?:{SEGMENT}-)?([0-9]+)/?'),
}
PLAIN_LINK = re.compile(r'https://[^\s<>"\']+', re.I)


def item_key(url: str):
    """Return the marketplace and item ID for an individual https link."""
    if not isinstance(url, str) or len(url) > 4096 or re.search(r'[\s\\\x00-\x1f\x7f]', url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.username is not None or parts.password is not None or parts.port not in (None, 443):
            return None
        host = (parts.hostname or '').removeprefix('www.')
        if host == 'm.kleinanzeigen.de':
            host = 'kleinanzeigen.de'
        if host not in MARKETS or re.search(r'%(?:2f|5c|25)|%(?![a-f\d]{2})', parts.path, re.I):
            return None
        path = unquote(parts.path, errors='strict')
        if any(part in ('.', '..') for part in path.split('/')):
            return None
        platform, pattern = MARKETS[host]
        match = re.fullmatch(pattern, path, re.I)
        if match:
            return platform, next(group for group in match.groups() if group)
    except (ValueError, UnicodeError):
        pass
    return None


class _Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.links.extend(value for key, value in attrs if key == 'href' and value)


class _HeldMail(Exception):
    """A permanent size/format limit; keep the UID for manual inspection."""


def _candidates(raw):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    pending = [message]
    items = {}
    while pending:
        part = pending.pop()
        if part.get_content_disposition() == 'attachment' or part.get_filename() or part.get_content_maintype() == 'message':
            continue
        if part.is_multipart():
            pending.extend(reversed(list(part.iter_parts())))
            continue
        kind = part.get_content_type()
        if kind not in ('text/plain', 'text/html'):
            continue
        # URLs are normally ASCII even when the mail's declared charset is wrong.
        try:
            body = part.get_content()
        except LookupError:
            body = (part.get_payload(decode=True) or b'').decode('utf-8', 'replace')
        if kind == 'text/html':
            anchors = _Anchors()
            anchors.feed(body)
            anchors.close()
            links = anchors.links
        else:
            links = (match.group().rstrip('.,;:!?)]}') for match in PLAIN_LINK.finditer(body))
        for link in links:
            key = item_key(link)
            if not key or key in items:
                continue
            if len(items) == LINK_LIMIT:
                raise _HeldMail('excess_links')
            platform, number = key
            parts = urlsplit(link)
            # All supported IDs live in the path. Never store tracking parameters.
            url = urlunsplit(('https', parts.hostname, parts.path, '', ''))
            items[key] = {'id': BaseScraper()._make_id(platform.lower(), number), 'url': url,
                          'platform': platform, 'title': '', 'description': '', 'source': 'search',
                          '_native_mail': True, '_query_identity_unverified': True, '_direct_item_candidate': True}
    return list(items.values())


class _ProtocolError(Exception):
    """Sanitised error with a fixed stage name, never raw server replies."""


def _number(client, name):
    _, data = client.response(name)
    if not data or not isinstance(data[0], bytes) or not data[0].isdigit() or not 0 < int(data[0]) <= 2**32:
        raise _ProtocolError('select_metadata')
    return int(data[0])


def _fetch(client, uid):
    # Partial BODY.PEEK both bounds the literal and leaves the read flag alone.
    status, rows = client.uid('FETCH', str(uid), f'(UID RFC822.SIZE BODY.PEEK[]<0.{BYTE_LIMIT}>)')
    if status != 'OK' or not rows:
        raise _ProtocolError('fetch')
    literal = None
    meta = []
    for row in rows:
        if isinstance(row, bytes):
            meta.append(row)
        elif isinstance(row, tuple) and len(row) == 2 and all(isinstance(v, bytes) for v in row):
            if literal is not None:
                raise _ProtocolError('fetch_literal')
            head, literal = row
            meta.append(head)
    headers = b' '.join(meta)
    identities = re.findall(rb'\bUID (\d+)\b', headers, re.I)
    sizes = re.findall(rb'\bRFC822\.SIZE (\d+)\b', headers, re.I)
    body_marker = re.search(rb'\bBODY\[\](?:<0>)?\s+\{\d+\}', headers, re.I)
    if literal is None or len(identities) != 1 or int(identities[0]) != uid or len(sizes) != 1 or not body_marker:
        raise _ProtocolError('fetch_identity')
    size = int(sizes[0])
    if size > BYTE_LIMIT:
        raise _HeldMail('oversized')
    if len(literal) != size:
        raise _ProtocolError('fetch_incomplete')
    if not literal:
        raise _HeldMail('invalid')
    return literal


def _checkpoint(conn, scope, validity, uid, held=None, messages=0, links=0, no_links=0):
    with conn:
        if held:
            conn.execute('INSERT OR REPLACE INTO native_mail_held VALUES (?,?,?,?,?)',
                         (scope, validity, uid, held, time.time()))
        at = time.time()
        conn.execute('''INSERT INTO native_mail_cursor VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(scope,validity)
            DO UPDATE SET last_uid=excluded.last_uid, messages=messages+excluded.messages,
            links=links+excluded.links, no_links=no_links+excluded.no_links,
            last_message_at=max(last_message_at,excluded.last_message_at),
            last_link_at=max(last_link_at,excluded.last_link_at)
            WHERE excluded.last_uid>last_uid''',
            (scope, validity, uid, messages, links, no_links, at if messages else 0, at if links else 0))


def _consume(client, queue, scope, validity, next_uid, message_count, health):
    conn = queue.conn
    conn.execute('''CREATE TABLE IF NOT EXISTS native_mail_cursor (
        scope TEXT, validity INTEGER, last_uid INTEGER, messages INTEGER, links INTEGER, no_links INTEGER,
        last_message_at REAL, last_link_at REAL, PRIMARY KEY(scope,validity))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS native_mail_held (
        scope TEXT, validity INTEGER, uid INTEGER, reason TEXT, since REAL, PRIMARY KEY(scope,validity,uid))''')
    row = conn.execute('SELECT last_uid FROM native_mail_cursor WHERE scope=? AND validity=?', (scope, validity)).fetchone()
    last = row[0] if row else 0
    last_possible = next_uid - 1
    if last > last_possible:
        raise _ProtocolError('uid_regression')
    deadline = time.monotonic() + 25
    processed = 0
    if message_count == 0:
        # The read-only SELECT snapshot has no messages. A high UIDNEXT can
        # reflect years of expunged mail, and new deliveries get greater UIDs.
        _checkpoint(conn, scope, validity, last_possible)
        last = last_possible
    for _ in range(4):  # Bound the work even in a large, sparse folder.
        if last >= last_possible or processed >= MESSAGE_LIMIT or time.monotonic() >= deadline:
            break
        # Large numeric gaps cost a single SEARCH in ordinary dedicated folders:
        # even a four-billion-UID span returns at most the snapshot's count.
        upper = last_possible if message_count <= UID_WINDOW else min(last_possible, last + UID_WINDOW)
        status, rows = client.uid('SEARCH', None, 'UID', f'{last+1}:{upper}')
        if status != 'OK' or not rows or not isinstance(rows[0], bytes):
            raise _ProtocolError('search')
        tokens = rows[0].split()
        if any(not uid.isdigit() or not last < int(uid) <= upper for uid in tokens):
            raise _ProtocolError('search_identity')
        for uid in sorted(set(map(int, tokens))):
            if processed >= MESSAGE_LIMIT or time.monotonic() >= deadline:
                break
            held = ''
            candidates = []
            try:
                raw = _fetch(client, uid)
                try:
                    candidates = _candidates(raw)
                except (MessageError, ValueError, TypeError, RecursionError, AssertionError):
                    raise _HeldMail('invalid') from None
                if candidates:
                    # Commit candidates before the cursor. Replaying a crash
                    # between commits upserts the same queue keys and leases.
                    queue.put(candidates)
                    for item in candidates:
                        record_candidate(item, 'discovered', discovery_source='Native mail')
                    health['links_queued'] += len(candidates)
                else:
                    health['no_item_links'] += 1
            except _HeldMail as exc:
                held = str(exc)
                health[held] += 1
            _checkpoint(conn, scope, validity, uid, held, 1, len(candidates), int(not candidates and not held))
            last = uid
            processed += 1
            health['messages'] += 1
        else:
            # An OK SEARCH is authoritative for gaps, including expunged UIDs.
            _checkpoint(conn, scope, validity, upper)
            last = upper
            continue
        break
    health['backlog'] = last < last_possible
    totals = conn.execute('''SELECT messages,links,no_links,last_message_at,last_link_at FROM native_mail_cursor
        WHERE scope=? AND validity=?''', (scope, validity)).fetchone()
    if totals:
        health.update(zip(('messages_total','links_queued_total','no_item_links_total','last_message_at','last_link_at'), totals))
    health['held_total'] = conn.execute('SELECT COUNT(*) FROM native_mail_held WHERE scope=? AND validity=?',
                                       (scope, validity)).fetchone()[0]


def _poll():
    settings = [os.getenv('NATIVE_MAIL_IMAP_' + key, '') for key in ('HOST', 'USER', 'PASSWORD')]
    host, username, password = settings
    folder = os.getenv('NATIVE_MAIL_IMAP_FOLDER') or 'INBOX'
    health = {'checked': time.time(), 'state': 'ok', 'configured': all(settings), 'messages': 0,
              'links_queued': 0, 'no_item_links': 0, 'oversized': 0, 'invalid': 0, 'excess_links': 0,
              'held_total': 0, 'backlog': None, 'error': ''}
    if not any(settings):
        health['state'] = 'disabled'
        previous = read(HEALTH_KEY, {})
        if previous.get('state') != 'disabled':
            write(HEALTH_KEY, health)
        return health
    if not all(settings):
        health['state'] = 'incomplete'
        write(HEALTH_KEY, health)
        return health
    stage = 'configuration'
    try:
        if (not re.fullmatch(r'[A-Za-z0-9.-]+', host) or not folder.isascii()
                or any(re.search(r'[\x00-\x1f\x7f]', value) for value in (*settings, folder))):
            raise _ProtocolError(stage)
        def quoted(value):
            return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'
        scope = hashlib.sha256('\0'.join((host.lower(), username, folder)).encode()).hexdigest()
        stage = 'tls'
        with imaplib.IMAP4_SSL(host, port=993, ssl_context=ssl.create_default_context(), timeout=8) as client:
            stage = 'authentication'
            if client.login(quoted(username), password)[0] != 'OK':
                raise _ProtocolError(stage)
            stage = 'select'
            status, counts = client.select(quoted(folder), readonly=True)
            if status != 'OK' or not counts or not isinstance(counts[0], bytes) or not counts[0].isdigit():
                raise _ProtocolError(stage)
            validity, next_uid = _number(client, 'UIDVALIDITY'), _number(client, 'UIDNEXT')
            stage = 'ingestion'
            with DiscoveryQueue(NAMESPACE) as queue:
                _consume(client, queue, scope, validity, next_uid, int(counts[0]), health)
        if health['held_total']:
            health['state'] = 'partial'
    except Exception as exc:
        health['state'] = 'error'
        health['error'] = str(exc) if isinstance(exc, _ProtocolError) else f'{stage}:{type(exc).__name__}'
    write(HEALTH_KEY, health)
    return health


async def poll_native_mail() -> dict:
    """Poll once off the scheduler event loop and return secret-free diagnostics."""
    return await asyncio.to_thread(_poll)
