"""
Telegram commands via long polling (getUpdates) — no public URL needed.

  /cauta   start a search cycle now
  /status  last cycle + per-source health
  /active  Zeta listings seen live in the last 3 days
  /help

Only messages from Config.TELEGRAM_CHAT_ID are honoured.
"""

import asyncio
import html
import logging
from datetime import datetime

import httpx
from config import Config

log = logging.getLogger(__name__)


class TelegramCommands:
    def __init__(self, token: str, chat_id: str, on_search, is_searching, status_tracker, database_factory, notifier):
        self.token = token
        self.chat_id = str(chat_id)
        self.on_search = on_search          # async callable → runs a cycle
        self.is_searching = is_searching    # callable → bool
        self.status_tracker = status_tracker
        self.database_factory = database_factory
        self.notifier = notifier
        self.offset = self._load_offset()

    # Persist the update offset so a restart never re-executes the last command.
    @staticmethod
    def _load_offset() -> int:
        try:
            from database import connect
            conn = connect()
            conn.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
            row = conn.execute("SELECT value FROM kv WHERE key = 'telegram_offset'").fetchone()
            conn.close()
            return int(row[0]) if row else 0
        except Exception as e:
            log.debug(f"telegram offset load failed: {e}")
            return 0

    def _save_offset(self) -> None:
        try:
            from database import connect
            conn = connect()
            conn.execute("INSERT OR REPLACE INTO kv VALUES ('telegram_offset', ?, ?)",
                         (str(self.offset), datetime.utcnow().isoformat()))
            conn.commit()
            conn.close()
        except Exception as e:
            log.debug(f"telegram offset save failed: {e}")

    async def run(self) -> None:
        if not self.token or not self.chat_id:
            log.info("Telegram commands disabled (no token/chat id)")
            return
        url = f"https://api.telegram.org/bot{self.token}/getUpdates"
        async with httpx.AsyncClient(timeout=70) as client:
            # A webhook set once in the past makes getUpdates answer 409 forever — clear it.
            try:
                await client.post(f"https://api.telegram.org/bot{self.token}/deleteWebhook",
                                  json={"drop_pending_updates": False})
            except Exception as e:
                log.debug("deleteWebhook failed (%s)", type(e).__name__)
            log.info("💬 Telegram commands active: /cauta /status /active /help")
            while True:
                try:
                    resp = await client.get(url, params={"timeout": 50, "offset": self.offset,
                                                         "allowed_updates": '["message","callback_query"]'})
                    if resp.status_code == 409:
                        # Usually the previous container still polling during a deploy overlap.
                        log.info("Telegram getUpdates 409 (previous container still polling) — retrying in 60s")
                        await asyncio.sleep(60)
                        continue
                    if resp.status_code != 200:
                        log.warning(f"Telegram getUpdates HTTP {resp.status_code}: {resp.text[:120]}")
                        await asyncio.sleep(15)
                        continue
                    updates = resp.json().get("result", [])
                    for update in updates:
                        await self._dispatch_guarded(update)
                        self.offset = max(self.offset, int(update["update_id"]) + 1)
                        self._save_offset()
                except Exception as e:
                    log.warning("Telegram polling error (%s)", type(e).__name__)
                    await asyncio.sleep(15)

    async def _dispatch_guarded(self, update: dict) -> None:
        """A failing command must not block every later button press.

        Without this, getUpdates returns the same update forever and «Am văzut»
        never reaches the database. Transient failures still get three tries.
        """
        for attempt in range(1, 4):
            try:
                return await self._dispatch(update)
            except Exception as exc:
                log.error("Telegram update %s failed (%s, attempt %s/3)", update.get("update_id"),
                          type(exc).__name__, attempt, exc_info=attempt == 3)
                if attempt < 3:
                    await asyncio.sleep(attempt)

    async def _dispatch(self, update: dict) -> None:
        if update.get("callback_query"):
            await self._handle_callback(update["callback_query"])
        else:
            await self._handle(update.get("message") or {})

    async def _handle_callback(self, callback: dict) -> None:
        import re
        from alert_receipts import AlertReceipts
        message = callback.get("message") or {}
        chat_id = str((message.get("chat") or {}).get("id", ""))
        data = callback.get("data", "")
        if chat_id != self.chat_id or not re.fullmatch(r"(?:seen|not_violin|ended|fake|clear_fake):[a-f0-9]{24}", data):
            return
        action, receipt_id = data.split(':', 1)
        receipts = AlertReceipts()
        try:
            acknowledged = (receipts.acknowledge(receipt_id, chat_id) if action == 'seen' else
                            receipts.feedback(receipt_id, chat_id, action))
            state = receipts.feedback_state(receipt_id,chat_id) if acknowledged else {}
        finally:
            receipts.close()
        await self.notifier._post("answerCallbackQuery", {
            "callback_query_id": callback.get("id"),
            "text": ("FAKE salvat pentru acest anunț. Reamintirile sunt oprite." if action == 'fake' else
                     "FAKE anulat. Căutările rămân active; alarmele vechi rămân oprite." if action == 'clear_fake' else
                     "Confirmat. Am oprit reamintirile." if action == 'seen' else
                     "Corecție salvată. Am oprit reamintirile acestui anunț.") if acknowledged else "Alerta nu mai este disponibilă.",
        })
        if acknowledged:
            from pushover_notifier import PushoverNotifier
            await PushoverNotifier().cancel(receipt_id)
            await self.notifier._post("editMessageReplyMarkup", {
                "message_id": message.get("message_id"),
                "reply_markup": self.notifier._alert_buttons(receipt_id,self.notifier._normalize_url(state['url']),
                    acknowledged=state['acknowledged'],fake=state['fake']),
            })

    async def _handle(self, message: dict) -> None:
        chat_id = str((message.get("chat") or {}).get("id", ""))
        text = (message.get("text") or "").strip()
        if chat_id != self.chat_id or not text.startswith("/"):
            return
        cmd = text.split()[0].lower().split("@")[0]
        log.info(f"💬 Telegram command {cmd}")
        if cmd in ("/cauta", "/search", "/run"):
            if self.is_searching():
                await self.notifier.send("⏳ O căutare rulează deja. Așteaptă să se termine.")
                return
            await self.notifier.send("🔍 Pornesc căutarea acum. Durează 1-3 minute, alertele vin pe măsură ce apar.")
            asyncio.create_task(self._search_and_report())
        elif cmd == "/status":
            await self.notifier.send_long(self._status_text())
        elif cmd in ("/resurse", "/resources"):
            from resource_monitor import text as resource_text
            await self.notifier.send_long(resource_text())
        elif cmd in ("/active", "/activ", "/live"):
            await self.notifier.send_long(self._active_text())
        elif cmd in ("/poze", "/photos"):
            await self.notifier.send_long(self._photo_text())
        elif cmd in ("/verifica", "/verify"):
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.notifier.send("Trimite /verifica urmat de linkul anunțului.")
            else:
                await self._verify_url(parts[1].strip())
        else:
            await self.notifier.send(
                "🎻 <b>Comenzi</b>\n"
                "/cauta — pornește o căutare acum\n"
                "/status — starea surselor și ultimul ciclu\n"
                "/resurse — consum, limite și starea rezervelor\n"
                "/active — viorile Zeta văzute live în ultimele 3 zile\n"
                "/poze — viori fără marcă în text, care seamănă în poze cu o Zeta\n"
                "/verifica LINK — verifică un anunț și istoricul notificării\n"
                "🔔 Alertele cu viori se repetă după 10 min, apoi la 30 min, până apeși «Am văzut».\n"
                "🚩 FAKE — marchezi anunțul suspect și oprești alertele lui; «Anulează FAKE» corectează o apăsare greșită.\n"
                "/help — acest mesaj"
            )

    async def _verify_url(self, url: str) -> None:
        from offer_verifier import verify_offer, public_url
        from filters import classify
        if not public_url(url):
            await self.notifier.send("Linkul trebuie să fie o pagină publică HTTP/HTTPS.")
            return
        listing = {"url": url, "title": "", "description": "", "source": "search"}
        async with httpx.AsyncClient(timeout=20) as client:
            state, why = await verify_offer(listing, client)
        labels = {"live": "Ofertă verificată", "unknown": "Disponibilitate neverificată",
                  "dead": "Anunț / licitație încheiată", "non_sale": "Fără ofertă de vânzare"}
        lines = [f"🔎 <b>{labels.get(state, state)}</b>", html.escape(why)]
        from listing_feedback import hold_reason as feedback_hold
        if feedback_hold(url):
            lines.append('🚩 <b>FAKE — marcat de tine.</b> Acest marcaj nu dovedește automat autenticitatea instrumentului sau frauda.')
        if listing.get("title"):
            lines.append(html.escape(listing["title"][:250]))
            reason = classify(listing)
            if reason:
                reasons = {"noise": "publicație, accesoriu sau alt instrument", "intent": "nu este un anunț de vânzare",
                           "new_stock": "instrument nou", "other_brand": "altă marcă", "non_zeta": "nu pot identifica o vioară Zeta",
                           "sold": "vândut / încheiat", "non_sale": "articol / recenzie"}
                lines.append("Filtru: " + reasons.get(reason, reason))
            else:
                lines.append("🎻 Recunoscut ca vioară Zeta; trece filtrele.")
        db = self.database_factory()
        try:
            notified = db.was_url_alerted(url)
        finally:
            db.close()
        lines.append("📬 Apare în istoricul notificărilor." if notified else "📭 Nu apare în istoricul notificărilor păstrat.")
        from candidate_audit import candidate_history
        for stage, why, stamp in candidate_history(url, 4):
            at = datetime.utcfromtimestamp(stamp).strftime('%d.%m %H:%M UTC')
            lines.append(html.escape(f'{at}: {stage} — {why}'))
        lines.append("Verificarea arată starea actuală; nu reconstituie o căutare din trecut.")
        await self.notifier.send("\n".join(lines))

    async def _search_and_report(self) -> None:
        try:
            count = await self.on_search()
            await self.notifier.send(f"✅ Căutare terminată: {count} anunț(uri) noi.")
        except Exception as e:
            log.error(f"/cauta error: {e}")
            await self.notifier.send(f"❌ Eroare la căutare: {html.escape(str(e))[:200]}")

    def _status_text(self) -> str:
        st = self.status_tracker.get_status()
        last = st.get("last_cycle") or {}
        lines = ["📊 <b>Status</b>"]
        hours = ", ".join(f"{int(h.strip()):02d}:00" for h in Config.SEARCH_HOURS.split(",") if h.strip().isdigit())
        lines.append(f"🕒 Program: {hours} · {html.escape(Config.SEARCH_TIMEZONE)}")
        if last:
            lines.append(f"Ultimul ciclu: {html.escape(str(last.get('run_at', ''))[:16])} UTC, "
                         f"{last.get('duration_seconds', 0)}s, {last.get('new_listings', 0)} noi, "
                         f"{last.get('raw_listings', 0)} articole citite")
        scrapers = st.get("scrapers") or {}
        for name, s in sorted(scrapers.items()):
            raw = s.get("raw", 0) or 0
            if raw < 0:
                lines.append(f"⚪ {html.escape(name)}: sărit (neconfigurat sau cotă)")
                continue
            flag = "🔴" if s.get("error") else ("🟡" if raw == 0 and not (s.get("details") or {}).get("requests_ok") else "🟢")
            lines.append(f"{flag} {html.escape(name)}: {raw} citite, {s.get('new', 0)} noi"
                         + (f", {s.get('zero_streak')} cicluri pe 0" if s.get("zero_streak") else ""))
            if s.get("error"):
                lines.append("  " + html.escape(str(s["error"])[:100]))
            rejected = (s.get("details") or {}).get("rejected") or {}
            if rejected:
                lines.append("  Filtre: " + html.escape(", ".join(f"{reason}={count}" for reason, count in rejected.items()))[:180])
        lines.append(f"🕒 {datetime.utcnow():%Y-%m-%d %H:%M} UTC")
        return "\n".join(lines)

    def _photo_text(self) -> str:
        from visual_model import FAMILIES
        from visual_search import saved_reviews
        db = self.database_factory()
        try:
            rows, total = saved_reviews(db)
        finally:
            db.close()
        if not rows:
            return "📷 Nicio potrivire foto nerezolvată."
        lines = [f"📷 <b>{total} potriviri doar după poze</b>",
                 "Marca nu apare în anunț, iar asemănarea greșește des. Uită-te tu la poze; de aceea nu primești alertă."]
        for item in rows:
            match = item.get('_visual_match') or {}
            family = FAMILIES.get(match.get('family'), 'model neclar')
            seen = datetime.utcfromtimestamp(item['_review_created']).strftime('%d.%m')
            lines.append(f"• {html.escape(str(item.get('title') or 'Fără titlu')[:70])} — {html.escape(str(item.get('price') or 'N/A'))} "
                         f"[{html.escape(str(item.get('platform') or '')[:20])}, {seen}, seamănă cu: {html.escape(family)}]\n"
                         f"  {html.escape(item['url'])}")
        return "\n".join(lines)

    def _active_text(self) -> str:
        db = self.database_factory()
        try:
            rows = db.active_listings(days=3)
        finally:
            db.close()
        if not rows:
            return "📭 Nicio vioară Zeta văzută live în ultimele 3 zile."
        lines = [f"🎻 <b>{len(rows)} anunț(uri) Zeta active</b> (văzute în ultimele 3 zile)"]
        for r in rows[:25]:
            lines.append(f"• {html.escape(r['title'][:60])} — {html.escape(r['price'])} "
                         f"[{html.escape(r['platform'][:20])}]\n  {html.escape(r['url'])}")
        return "\n".join(lines)
