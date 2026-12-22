"""One bad row, card, button or provider refusal must not stop the others. Offline."""
import asyncio
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

TEMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(TEMP.name) / "bot.db")
os.environ["PUSHOVER_APP_TOKEN"] = os.environ["PUSHOVER_USER_KEY"] = ""
import database
database.DB_PATH = os.environ["DB_PATH"]
import main
from config import Config
from notifier import TelegramNotifier
from price_tracker import PriceTracker
from provider_state import write
from scrapers.apify_facebook import ApifyFacebookScraper, store
from scrapers.base import BaseScraper
from telegram_commands import TelegramCommands


def offer(number, title="Zeta Jazz Fusion JV5 electric violin"):
    return {"id": f"v{number}", "title": title, "price": "2000 USD", "platform": "Reverb", "condition": "Used",
            "location": "US", "url": f"https://reverb.com/item/{number}-zeta", "description": "", "relevance_score": 8}


class Isolated(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(database, "DB_PATH", str(Path(self.temp.name) / "bot.db"))
        self.patch.start()
        self.db, self.prices = database.Database(), PriceTracker()

    def tearDown(self):
        self.prices.close()
        self.db.close()
        self.patch.stop()
        self.temp.cleanup()


class OutboxTests(Isolated):
    async def retry(self, verify, *, due=True):
        self.sent = []

        async def deliver(_notifier, db, _prices, listings):
            self.sent += [item["id"] for item in listings]
            for item in listings:
                db.discard_pending(item["url"])
            return len(listings)
        with patch.object(main, "_verify_delivery_offer", side_effect=verify), patch.object(main, "_deliver", side_effect=deliver):
            return await main._retry_outbox(None, self.db, self.prices, due=due)

    async def test_crashing_offer_does_not_block_later_ones(self):
        for n in (1, 2, 3):
            self.db.enqueue(offer(n))

        async def verify(listing, _http):
            if listing["id"] == "v1":
                raise RecursionError("page parser")
            return "alive", "ok"
        self.assertEqual(await self.retry(verify), 2)
        self.assertEqual(self.sent, ["v2", "v3"])
        self.assertEqual([item["id"] for item in self.db.pending()], ["v1"])
        self.assertEqual(self.db.pending(due=True), [])

    async def test_slow_page_is_unknown_and_an_identified_violin_is_still_sent(self):
        self.db.enqueue(offer(1))

        async def verify(_listing, _http):
            await asyncio.sleep(5)
        with patch.object(main, "OUTBOX_OFFER_TIMEOUT_SEC", .05):
            self.assertEqual(await self.retry(verify), 1)

    async def test_unresolved_rows_cannot_starve_a_new_violin(self):
        weak = [{**offer(n, "Zeta violin"), "source": "search", "_query_identity_unverified": True} for n in range(100, 140)]
        for item in weak:
            self.db.enqueue(item)
        self.db.enqueue(offer(1))

        async def verify(_listing, _http):
            return "unknown", "HTTP 403"
        await self.retry(verify)
        first = list(self.sent)
        await self.retry(verify)
        self.assertIn("v1", first + self.sent)
        self.assertEqual(len(self.db.pending(limit=100)), 40)  # retained, not dropped

    def test_backoff_grows_to_one_hour_and_delivery_clears_it(self):
        self.db.enqueue(offer(1))
        url, waits = offer(1)["url"], []
        for _ in range(8):
            self.db.defer_pending(url)
            waits.append(round((self.db.conn.execute("SELECT next_attempt FROM pending_retry").fetchone()[0] - time.time()) / 60))
        self.assertEqual(waits, [2, 4, 8, 16, 32, 60, 60, 60])
        self.db.discard_pending(url)
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM pending_retry").fetchone()[0], 0)

    def test_unreadable_payload_is_skipped(self):
        self.db.enqueue(offer(1))
        self.db.enqueue(offer(2))
        self.db.conn.execute("UPDATE pending_alerts SET payload='{' WHERE url LIKE '%/1-zeta%' OR url LIKE '%/1'")
        self.db.conn.commit()
        self.assertEqual([item["id"] for item in self.db.pending()], ["v2"])


class CardTests(Isolated):
    async def test_malformed_card_keeps_its_neighbours_and_runs_the_source_once(self):
        class Source(BaseScraper):
            name, runs = "Fixture", 0

            async def search(self):
                Source.runs += 1
                return [{**offer(1), "title": None}, {**offer(2), "title": ["Zeta violin"]},
                        {**offer(3), "url": "https://[broken/1"}, {**offer(4), "price": 1250.5}, offer(9)]
        result = await main._run_scraper_with_resilience(Source(), self.db, self.prices, asyncio.Semaphore(1))
        self.assertEqual([item["id"] for item in result["new"]], ["v4", "v9"])
        self.assertEqual(result["new"][0]["price"], "1250.5")
        self.assertEqual(Source.runs, 1)


class TelegramTests(Isolated):
    def commands(self):
        notifier = TelegramNotifier("fake", "-1")
        return TelegramCommands("fake", "-1", on_search=AsyncMock(), is_searching=lambda: False,
                                status_tracker=None, database_factory=database.Database, notifier=notifier)

    async def test_poisoned_update_is_skipped_after_three_tries(self):
        bot, handled = self.commands(), []

        async def dispatch(update):
            handled.append(update["update_id"])
            if update["update_id"] == 7:
                raise KeyError("unexpected shape")
        polls = [httpx.Response(200, json={"result": [{"update_id": 7}, {"update_id": 8}]})]

        async def get(*_args, **_kwargs):
            if polls:
                return polls.pop()
            raise asyncio.CancelledError
        with patch.object(bot, "_dispatch", side_effect=dispatch), patch.object(httpx.AsyncClient, "get", side_effect=get), \
                patch.object(httpx.AsyncClient, "post", new=AsyncMock()), patch("telegram_commands.asyncio.sleep", new=AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await bot.run()
        self.assertEqual(handled, [7, 7, 7, 8])
        self.assertEqual(bot.offset, 9)

    async def test_long_status_is_split_without_losing_or_cutting_lines(self):
        notifier, parts = TelegramNotifier("fake", "-1"), []

        async def send(text, silent=False):
            parts.append(text)
            return True
        lines = [f"<b>Sursa {n}</b> " + "x" * 200 for n in range(60)]
        with patch.object(notifier, "send", side_effect=send):
            self.assertTrue(await notifier.send_long("\n".join(lines)))
        self.assertGreater(len(parts), 3)
        self.assertTrue(all(len(part) <= 3900 for part in parts))
        self.assertEqual("\n".join(parts).split("\n"), lines)


class FacebookPauseTests(Isolated):
    """Observed December 15: USD 5.0085 used of a USD 5 account ceiling."""
    def account(self, **changes):
        now = datetime.now(timezone.utc)
        return {"usage_usd": 5.0085, "account_usage_ceiling_usd": 5, "included_monthly_usd": 5, "error": "",
                "checked": now.timestamp() - 60, "usage_cycle": {
                    "startAt": (now - timedelta(days=17)).isoformat(), "endAt": (now + timedelta(days=13)).isoformat()}, **changes}

    async def test_known_ceiling_spends_no_request_guard_or_reservation(self):
        write("apify:account", self.account())
        scraper = ApifyFacebookScraper()
        scraper.reset_health()
        scraper._cursor = 4
        self.assertEqual(scraper._reserve("discovery", .065), "")
        self.assertEqual(scraper._reserve("details", .02), "")
        self.assertEqual(len(scraper.failures), 1)
        self.assertIn("paused until", scraper.failures[0])
        with store() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM apify_jobs").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM apify_state").fetchone()[0], 0)

    def test_only_fresh_complete_evidence_pauses(self):
        from resource_monitor import apify_paused_until, warning_events
        now = datetime.now(timezone.utc)
        self.assertIsNotNone(apify_paused_until(self.account()))
        for changes in ({"usage_usd": 4.9}, {"checked": now.timestamp() - 13 * 3600}, {"error": "HTTP 500"},
                        {"account_usage_ceiling_usd": None}, {"usage_cycle": {}},
                        {"usage_cycle": {"endAt": (now - timedelta(minutes=1)).isoformat()}}):
            with self.subTest(changes):
                self.assertIsNone(apify_paused_until(self.account(**changes)))
        messages = [text for _, text in warning_events({"apify_account": self.account()})]
        self.assertEqual(len(messages), 1)
        self.assertIn("OPRITĂ", messages[0])

    async def test_explicit_refusal_frees_the_reservation_but_uncertainty_keeps_it(self):
        for status, retained in ((402, 0), (403, 0), (500, 65000)):
            with self.subTest(status), tempfile.TemporaryDirectory() as temp, \
                    patch.object(database, "DB_PATH", str(Path(temp) / "fb.db")), \
                    patch.object(Config, "APIFY_DISCOVERY_TASK_ID", "Task1"):
                scraper = ApifyFacebookScraper()
                scraper.reset_health()
                scraper._cursor = 0
                transport = httpx.MockTransport(lambda _request: httpx.Response(status, json={}))
                async with httpx.AsyncClient(transport=transport) as client:
                    with self.assertRaises(RuntimeError):
                        await scraper._start(client, "discovery", [{"url": "https://www.facebook.com/marketplace/la/search/?query=zeta"}], .065)
                with store() as conn:
                    self.assertEqual(conn.execute("SELECT cap FROM apify_jobs").fetchone()[0], retained)


if __name__ == "__main__":
    unittest.main()
