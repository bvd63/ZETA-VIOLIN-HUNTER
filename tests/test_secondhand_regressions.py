"""Regression cases for model preferences and Mercari's first-page search plan."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import database
from config import Config
from discovery_queue import DiscoveryQueue
from filters import classify
from keywords import is_low_interest, preference_matches
from native_candidates import detail_priority
from offer_verifier import inspect_page
from scrapers.mercari_jp import MercariJPScraper


def listing(**fields):
    return {"title": "Instrument", "description": "", "model": "", "condition": "Used",
            "price": "1600 EUR", "url": "https://example.com/item/123", **fields}


class PreferenceTests(unittest.TestCase):
    def test_model_in_title_description_or_metadata_across_eight_languages(self):
        for model in ("Jazz Fusion", "JV5", "JV45", "Jean-Luc Ponty", "JLP5"):
            for word in ("violin", "violon", "viool", "Geige", "violino", "小提琴", "バイオリン", "바이올린"):
                for field in ("title", "description", "model"):
                    with self.subTest(model=model, word=word, field=field):
                        row = listing(title=f"Zeta {word}")
                        row[field] = f"{row[field]} {model}".strip()
                        self.assertEqual(classify(row), "")
                        self.assertEqual(detail_priority(row), 0)

    def test_indexed_jazz_summary_must_be_replaced_by_primary_text(self):
        row = listing(source="search", title="Zeta Geige", description="Zeta JV5")
        self.assertFalse(preference_matches(row))
        html = '<main><h1>Zeta Geige</h1><p id="description">Modell: Jazz Fusion, gebraucht.</p></main>'
        inspect_page(row, html, 200, row["url"])
        self.assertEqual(row["description"], "Modell: Jazz Fusion, gebraucht.")
        self.assertEqual(detail_priority(row), 0)

    def test_comparison_genre_compatibility_and_accessories_are_not_the_model(self):
        for body in ("Compatible with the JV5.", "Son proche, similaire à la Jazz Fusion.",
                     "Ähnlich wie die Zeta JV45.", "Fits Zeta Jazz Fusion and JV5.",
                     "Used with JV5 pickup.", "JV5用の弓", "I play jazz fusion.",
                     "I also own a JV5.", "Not the JV45 model.", "The JV5 is not for sale.",
                     "Compared to the Jazz Fusion, this instrument is lighter."):
            with self.subTest(body=body):
                self.assertFalse(preference_matches(listing(title="Zeta violin", description=body)))
        for title, body in (("Case for Zeta JV5 violin", "Hard shell case, fits Jazz Fusion."),
                            ("Pickup only", "Fits the JV45 violin."), ("Zeta violin case", "Model: JV45.")):
            with self.subTest(title=title):
                self.assertNotEqual(classify(listing(title=title, description=body)), "")
                self.assertFalse(preference_matches(listing(title=title, description=body)))

    def test_actual_model_survives_comparison_and_strados_remains_eligible(self):
        for body in ("My model JV5, unlike the Strados, has five strings.",
                     "Sounds like a Strados. I am selling a Jazz Fusion.",
                     "I have not played this JV5 in a long time.",
                     "Used JV-45 with its original bridge and case."):
            with self.subTest(body=body):
                row = listing(title="Zeta violin", description=body)
                self.assertTrue(preference_matches(row))
                self.assertFalse(is_low_interest(row))
        for row in (listing(title="Zeta Strados violin", description="Similar to a Jazz Fusion."),
                    listing(title="Zeta violin", description="Model: Strados. Similar to Jazz Fusion.", finish="Sunburst"),
                    listing(title="ZETA バイオリン", description="ストラドス")):
            self.assertEqual(classify(row), "")
            self.assertTrue(is_low_interest(row))
            self.assertFalse(preference_matches(row))
        self.assertEqual(classify(listing(title="Zeta violin", description="CV44")), "")

    def test_primary_model_field_is_independent_and_overrides_incidental_history(self):
        for row in (listing(title="Zeta electric violin fits in a case", model="JV5", description="Good condition"),
                    listing(title="Zeta Jazz Fusion JV5", description="I own a Strados too."),
                    listing(title="Zeta Jazz Fusion JV5", description="Includes a case for my old Strados.")):
            self.assertEqual(classify(row), "")
            self.assertFalse(is_low_interest(row))
            self.assertTrue(preference_matches(row))


class MercariHealthTests(unittest.IsolatedAsyncioTestCase):
    async def run_mercari(self, search, constructor_error=None):
        scraper = MercariJPScraper()
        client = SimpleNamespace(search=search)

        def make_client():
            if constructor_error:
                raise constructor_error
            return client

        with patch.dict(sys.modules, {"mercapi": SimpleNamespace(Mercapi=make_client)}):
            cards = await scraper.search()
        return scraper, cards

    async def test_eight_valid_empty_queries(self):
        query = AsyncMock(return_value=SimpleNamespace(items=[]))
        scraper, cards = await self.run_mercari(query)
        self.assertEqual(cards, [])
        self.assertEqual(scraper.health_error(), "")
        self.assertEqual(scraper.requests_attempted, 8)
        self.assertEqual(scraper.discovery_queries_attempted, 8)
        self.assertEqual(scraper.requests_ok, 8)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (8, 8, 0))
        self.assertEqual(coverage["plan_status"], "complete")
        self.assertEqual([x["keyword"] for x in coverage["queries"]],
                         [call.args[0] for call in query.await_args_list])
        self.assertEqual([row["status"] for row in coverage["queries"]], ["empty"] * 8)

    async def test_quote_and_legacy_prices_survive_price_limits_without_sentinel(self):
        prices = [{"price": 9999999, "is_no_price": True, "real_price": None},
                  {"price": 9999999, "is_no_price": True}, {"price": 9999999},
                  {}, {"price": 0}, {"price": 9999999, "is_no_price": False},
                  {"price": 100000}, {"price": 200000, "real_price": 100000}]
        rows = [SimpleNamespace(id_=f"m12345{i}", name="Zeta JV5 violin", **fields)
                for i, fields in enumerate(prices)]
        query = AsyncMock(return_value=SimpleNamespace(items=rows))
        with patch.object(Config, "MIN_PRICE", 10), patch.object(Config, "MAX_PRICE", 2000):
            _, cards = await self.run_mercari(query)
        self.assertEqual([row["price"] for row in cards], ["See listing"] * 5 + ["100000 JPY"] * 2)
        self.assertNotIn("https://jp.mercari.com/item/m123455", [card["url"] for card in cards])
        self.assertEqual(query.await_count, 8)

    async def test_seller_declared_new_used_like_new_and_unknown_conditions(self):
        grades = [1, 2, 3, 4, 5, 6, "2", None, 0, 17, True, {}]
        rows = [SimpleNamespace(id_=f"m12345{i}", name="Zeta JV5 violin", price=100000,
                                item_condition_id=grade) for i, grade in enumerate(grades)]
        rows.append(SimpleNamespace(id_="m99999", name="Zeta JV5 violin", price=100000))
        query = AsyncMock(return_value=SimpleNamespace(items=rows))
        _, cards = await self.run_mercari(query)
        self.assertEqual([row["condition"] for row in cards],
                         ["New"] + ["Used"] * 6 + [""] * 6)
        with patch.object(Config, "CONDITION", "used"):
            self.assertEqual([classify(row) for row in cards], ["new_stock"] + [""] * 12)
        self.assertEqual(query.await_count, 8)

    async def test_all_timeouts_are_unavailable(self):
        scraper, cards = await self.run_mercari(AsyncMock(side_effect=TimeoutError))
        self.assertEqual(cards, [])
        self.assertIn("TimeoutError", scraper.health_error())
        self.assertEqual(scraper.discovery_queries_attempted, 8)
        self.assertEqual(scraper.requests_ok, 0)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (0, 0, 8))
        self.assertEqual(coverage["plan_status"], "unavailable")

    async def test_next_page_is_reported_and_inconsistent_empty_is_not_valid_zero(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 violin", price=200000)
        good = SimpleNamespace(items=[item], meta=SimpleNamespace(num_found=29, next_page_token="page2"))
        missing = SimpleNamespace(items=[], meta=SimpleNamespace(num_found=29))
        scraper, cards = await self.run_mercari(AsyncMock(side_effect=[good] + [missing] * 7))
        self.assertEqual(len(cards), 1)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"]), (1, 0, 7))
        self.assertEqual(coverage["further_pages_reported"], 1)
        self.assertEqual(coverage["queries"][1]["reported_total"], 29)
        self.assertEqual(coverage["plan_status"], "partial")

    async def test_explicit_closed_id_wins_in_either_order_without_losing_other_items(self):
        active = SimpleNamespace(id_="m123456", name="Zeta JV5 violin", status="ITEM_STATUS_ON_SALE", price=200000)
        other = SimpleNamespace(id_="m789012", name="Zeta JV45 violin", price=200000)
        for status in ("ITEM_STATUS_SOLD_OUT", "ITEM_STATUS_TRADING"):
            closed = SimpleNamespace(id_="m123456", status=status)
            for first, second in ((closed, active), (active, closed)):
                pages = [SimpleNamespace(items=[first, other]), SimpleNamespace(items=[None, second])]
                pages += [SimpleNamespace(items=[])] * 6
                scraper, cards = await self.run_mercari(AsyncMock(side_effect=pages))
                self.assertEqual([card["url"] for card in cards], ["https://jp.mercari.com/item/m789012"])
                self.assertEqual(scraper.coverage_stats["distinct_closed_ids"], 1)

    async def test_partial_access_preserves_later_cards_and_bounds_health_details(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 electric violin", price=200000)
        sold = SimpleNamespace(id_="m654321", name="Zeta JV45", status="ITEM_STATUS_SOLD_OUT", price=180000)
        query = AsyncMock(side_effect=[None, SimpleNamespace(), {"items": []}, TimeoutError(),
                                       SimpleNamespace(items=[None, item, sold]), SimpleNamespace(items=[]),
                                       SimpleNamespace(items=[item]), SimpleNamespace(items=[None])])
        scraper, cards = await self.run_mercari(query)
        self.assertEqual([card["url"] for card in cards], ["https://jp.mercari.com/item/m123456"])
        self.assertEqual(cards[0]["price"], "200000 JPY")
        self.assertEqual(scraper.fetched, 5)
        self.assertEqual(scraper.requests_attempted, 8)
        self.assertEqual(scraper.requests_ok, 4)
        coverage = scraper.coverage_stats
        self.assertEqual((coverage["valid"], coverage["empty"], coverage["failed"], coverage["partial"]),
                         (2, 1, 5, 1))
        self.assertEqual(coverage["invalid_cards"], 2)
        self.assertEqual(coverage["plan_status"], "partial")
        self.assertIn("schema", scraper.health_error())
        self.assertEqual([entry["keyword"] for entry in coverage["queries"]],
                         [call.args[0] for call in query.await_args_list])

    async def test_missing_dependency_and_failed_initialization_are_observable(self):
        search = AsyncMock()
        scraper, cards = await self.run_mercari(search, RuntimeError("test"))
        self.assertEqual(cards, [])
        self.assertEqual(scraper.requests_attempted, 0)
        self.assertEqual(scraper.coverage_stats["planned"], 8)
        self.assertIn("RuntimeError", scraper.health_error())
        self.assertFalse(scraper.skipped)
        search.assert_not_awaited()
        with patch.dict(sys.modules, {"mercapi": None}):
            scraper = MercariJPScraper()
            await scraper.search()
        self.assertIn("ModuleNotFoundError", scraper.health_error())
        self.assertEqual(scraper.coverage_stats["plan_status"], "unavailable")

    async def test_cancel_retains_received_items_and_propagates_cancellation(self):
        item = SimpleNamespace(id_="m123456", name="Zeta JV5 electric violin", price=200000)
        query = AsyncMock(side_effect=[SimpleNamespace(items=[item]), asyncio.CancelledError()])
        with tempfile.TemporaryDirectory() as folder, patch.object(database, "DB_PATH", str(Path(folder) / "db")):
            with self.assertRaises(asyncio.CancelledError):
                await self.run_mercari(query)
            with DiscoveryQueue("search:Mercari JP") as queue:
                retained = queue.claim(10)
        self.assertEqual(len(retained), 1)
        self.assertEqual(retained[0]["url"], "https://jp.mercari.com/item/m123456")
        self.assertTrue(retained[0]["_direct_item_candidate"])
        self.assertEqual(query.await_count, 2)


if __name__ == "__main__":
    unittest.main()
