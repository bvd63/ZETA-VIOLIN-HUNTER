"""Scrubbed public search, active, zero-match and removed Mercatino templates."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

TEMP = tempfile.TemporaryDirectory()
os.environ['DB_PATH'] = str(Path(TEMP.name) / 'mercatino.db')
import database
database.DB_PATH = os.environ['DB_PATH']
from collection_pages import collection_leads, known_collection_url, mercatino_item_id
from discovery_queue import DiscoveryQueue
from filters import classify
from offer_verifier import inspect_page, verify_offer
from scrapers.mercatino import MercatinoScraper, SEARCH_URL

ITEM = 'https://www.mercatinomusicale.com/mm/a_vendesi-violino-zeta_id8523256.html'
OTHER = ITEM.replace('8523256', '8389829')
ACTIVE = f"""<meta property="og:url" content="{ITEM}">
<h1 id="flymodal_title">Ricerca avanzata</h1>
<div id="ann_head"><h1>Vendesi violino zeta</h1><span class="cond">USATO PRIVATO</span>
<span class="code">Codice annuncio: #8523256</span></div>
<div id="anndesk_wrap"><p class="ann_desc_body">Vendesi bel Violino zeta usato pochissimo</p>
<div id="ann_maindata"><div id="przdata"><span class="prz">€2.400<span>,00</span></span></div>
<span>venduto da</span><div id="mainbtn"><a class="cta" onclick="chat('?ida=8523256#last')">
Contatta il venditore</a></div></div>
<div class="ann_contactdata_map"><span class="address">Tivoli (RM)</span></div></div>
<aside>Questo annuncio non è più disponibile. Zeta Jazz Fusion JV5.</aside>"""
REMOVED = """<title>Annuncio non trovato - Mercatino Musicale</title>
<div class="ann_notfound_main"><div class="boxmsg_warn">
<div class="tit"><b>Annuncio non trovato</b></div>
<p>L'annuncio che stai cercando non è più presente su Mercatino Musicale.</p></div></div>
<aside><a href="/mm/a_zeta-jv5_id1234567.html">Zeta JV5, €1900</a></aside>"""
CARD = f"""<div class="box_prod"><a class="box_prod_link" href="{ITEM}">
<span class="tit">Strumento elettrico</span><span class="desc">Vendesi bel Violino zeta</span>
<span class="place">Tivoli</span></a></div>"""
PAGE2 = '/mm/s_zeta_ct65-gp2-rp6-pg2.html'
RESULTS = f"""<div id="search_main"><div id="search_result">{CARD}
<div id="search_btm_pag"><a class="option" data-value="2" href="{PAGE2}">Pagina 2</a></div>
</div></div><footer>{CARD.replace('8523256', '7777777')}</footer>"""


def candidate():
    return {'url': ITEM, 'title': 'Zeta JV5', 'description': 'snippet', 'source': 'search'}


class MercatinoTests(unittest.TestCase):
    def test_exact_route_and_individual_id_only(self):
        self.assertTrue(known_collection_url(SEARCH_URL))
        self.assertEqual(mercatino_item_id(ITEM), '8523256')
        for endpoint in ('https://other.example', 'https://www.mercatinomusicale.com.evil.test',
                         'https://test@www.mercatinomusicale.com', 'https://www.mercatinomusicale.com:8443'):
            self.assertFalse(mercatino_item_id(endpoint + urlsplit(ITEM).path))
            self.assertFalse(known_collection_url(endpoint + urlsplit(SEARCH_URL).path))

    def test_primary_results_keep_nonliteral_title_and_exclude_foreign_footer_duplicates(self):
        malformed = CARD.replace(ITEM, 'https://[')
        page = RESULTS.replace(CARD, malformed + CARD + CARD + CARD.replace('www.mercatinomusicale.com', 'evil.test'))
        item = {'url': SEARCH_URL}
        self.assertEqual(inspect_page(item, page, 200, SEARCH_URL)[0], 'collection')
        leads = item['_collection_leads']
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]['url'], ITEM)
        self.assertEqual(leads[0]['title'], 'Strumento elettrico')
        self.assertIn('Violino zeta', leads[0]['description'])
        self.assertTrue(leads[0]['_query_identity_unverified'])

    def test_empty_search_with_full_recommended_catalog(self):
        no_match = RESULTS.replace('<div id="search_result">', '<div class="boxmsg_warn">'
                    '<div class="tit">La tua ricerca non ha prodotto risultati</div></div><div id="search_result">')
        self.assertEqual(collection_leads(BeautifulSoup(no_match, 'lxml'), SEARCH_URL, False), [])
        for missing in ('', '<div id="search_main">Please log in</div>', '<div id="search_main"><div id="search_result">x</div></div>'):
            self.assertEqual(inspect_page({'url': SEARCH_URL}, missing, 200, SEARCH_URL)[0], 'unknown')

    def test_paginated_expansion_advances_without_requeuing_earlier_pages(self):
        page2 = 'https://www.mercatinomusicale.com' + PAGE2
        link = '<a class="option" data-value="3" href="/mm/s_zeta_ct65-gp2-rp6-pg3.html">3</a>'
        html = RESULTS.replace('>Pagina 2</a>', '>Pagina 2</a>' + link)
        item = {'url': page2}
        self.assertEqual(inspect_page(item, html, 200, page2)[0], 'collection')
        self.assertEqual(len(item['_collection_leads']), 1)
        self.assertEqual([p['url'] for p in item['_collection_pages']], [page2.replace('pg2.html', 'pg3.html')])

    def test_native_search_queues_additional_pages_for_shared_verifier(self):
        scraper = MercatinoScraper()
        real_client = scraper.make_client
        def response(request):
            self.assertEqual(str(request.url), SEARCH_URL)
            return httpx.Response(200, text=RESULTS)
        with patch.object(scraper, 'make_client', side_effect=lambda **kw:
                          real_client(transport=httpx.MockTransport(response), **kw)):
            items = asyncio.run(scraper.search())
        self.assertEqual((len(items), scraper.fetched, scraper.discovery_queries_attempted, scraper.health_error()),
                         (1, 1, 1, ''))
        self.assertEqual(scraper.coverage_stats['additional_pages_queued'], 1)
        with DiscoveryQueue('search:' + scraper.name) as queue:
            self.assertEqual(urlsplit(queue.claim(1)[0]['url']).path, PAGE2)

    def test_live_from_bound_contact_used_condition_and_primary_identity(self):
        item = candidate()
        self.assertEqual(inspect_page(item, ACTIVE, 200, ITEM, checked_at=123)[0], 'live')
        self.assertEqual(item['title'], 'Vendesi violino zeta')
        self.assertEqual(item['description'], 'Vendesi bel Violino zeta usato pochissimo')
        self.assertEqual((item['price'], item['condition'], item['location']), ('€2.400,00', 'USATO PRIVATO', 'Tivoli (RM)'))
        self.assertEqual(item['_primary_available_at'], 123)
        self.assertEqual(classify(item), '')
        item = candidate()
        inspect_page(item, ACTIVE.replace('USATO PRIVATO', 'NUOVO'), 200, ITEM)
        self.assertEqual(classify(item), 'new_stock')

    def test_removed_sold_and_mismatched_contact(self):
        self.assertEqual(inspect_page(candidate(), REMOVED, 200, ITEM)[0], 'dead')
        self.assertEqual(inspect_page(candidate(), ACTIVE.replace('usato pochissimo', '. Il violino è stato venduto.'), 200, ITEM)[0], 'dead')
        self.assertEqual(inspect_page(candidate(), ACTIVE.replace('usato pochissimo', 'venduto con custodia'), 200, ITEM)[0], 'live')
        item = candidate()
        self.assertEqual(inspect_page(item, ACTIVE.replace('ida=8523256', 'ida=999'), 200, ITEM)[0], 'unknown')
        self.assertTrue(item['_availability_conflict'])

    def test_seller_status_labels_take_precedence_over_contact(self):
        examples = (
            ('[VENDUTO] Violino Zeta', '', 'dead'),
            ('Violino Zeta [VENDUTO]', '', 'dead'),
            ('Violino Zeta', 'VENDUTO. Grazie!', 'dead'),
            ('[RISERVATO] Violino Zeta', '', 'unknown'),
            ('Violino Zeta', 'PRENOTATO', 'unknown'),
            ('Violino Zeta', "Il mio primo violino è stato venduto. Questo è ancora disponibile.", 'live'),
            ('Violino Zeta', 'Venduto da privato. Come nuovo.', 'live'),
            ('Violino Zeta', 'VENDUTO. Questo è ancora disponibile.', 'unknown'),
        )
        for title, description, state in examples:
            with self.subTest(title=title, description=description):
                item = candidate()
                page = ACTIVE.replace('Vendesi violino zeta', title).replace(
                    'Vendesi bel Violino zeta usato pochissimo', description)
                self.assertEqual(inspect_page(item, page, 200, ITEM)[0], state)
                if state == 'unknown':
                    self.assertTrue(item['_availability_conflict'])

    def test_primary_id_mismatch_and_unbound_layout_never_verify(self):
        for html in (ACTIVE.replace('#8523256', '#999'), ACTIVE.replace(ITEM, OTHER),
                     '<aside><h1>Zeta Jazz Fusion</h1>For sale €1400</aside>'):
            item = candidate()
            self.assertEqual(inspect_page(item, html, 200, ITEM)[0], 'unknown')
            self.assertFalse(item.get('_primary_content_checked'))
        self.assertEqual(inspect_page(candidate(), REMOVED, 404, OTHER)[0], 'unknown')
        self.assertEqual(inspect_page(candidate(), REMOVED, 403, ITEM)[0], 'unknown')
        self.assertEqual(inspect_page(candidate(), '', 410, ITEM)[0], 'dead')

    def test_redirect_is_checked_before_contacting_other_listing(self):
        requested = []
        def respond(request):
            requested.append(str(request.url))
            return httpx.Response(302, headers={'Location': OTHER})
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                return await verify_offer(candidate(), client)
        with patch('offer_verifier.public_dns', return_value=True):
            self.assertEqual(asyncio.run(run())[0], 'unknown')
        self.assertEqual(requested, [ITEM])

    def test_bare_host_queue_history_reuses_id_and_readable_public_link(self):
        requested = []
        def respond(request):
            requested.append(str(request.url))
            if str(request.url) != ITEM:
                return httpx.Response(301, headers={'Location': 'https://www.mercatinomusicale.com/'})
            return httpx.Response(200, text=ACTIVE)
        item = {**candidate(), 'url': ITEM.replace('www.', '')}
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                return await verify_offer(item, client)
        with patch('offer_verifier.public_dns', return_value=True):
            self.assertEqual(asyncio.run(run())[0], 'live')
        self.assertEqual((requested, item['url']), ([ITEM], ITEM))


if __name__ == '__main__':
    unittest.main()
