"""Labelled seller wording: complete Zeta violins versus parts, other goods and closed ads.

Constructed from common marketplace phrasing, so the score is a regression floor,
not a measured recall on real listings. Before December 22 the same rows gave
75 of 95 violins accepted and 36 of 80 other objects refused.
"""
import unittest

from filters import classify
from native_candidates import incomplete_pickup_card

VIOLINS = [
    ('Zeta Jazz Fusion JV5 5-string electric violin', "Plays great. I'm selling with a leather jacket pocket gig bag."),
    ('Zeta electric violin', 'Ships in a ski bag. No longer play. Pants not included :)'),
    ('Zeta Strados electric violin', 'Great sound through any effects, fx or preamp. Not a copy.'),
    ('Zeta violin', "Selling my late father's instrument, he played in a review band. Case has a broken latch."),
    ('Zeta Violin JV44 with MIDI controller', 'Includes Synthony II'),
    ('Zeta Strados violin with VC-225 MIDI controller', ''),
    ('Zeta VC-225 and Zeta Jazz violin', ''),
    ('Zeta violin + VC-225', ''),
    ('Zeta Jazz JV - 204 - Black', '', {'brand': 'Zeta'}),
    ('Very fine Old violin Zeta Midi 5 strings the best motherboard inside. 2001 year', ''),
    ('Rare ZETA PV244 Professional Series Serial #25 | Excellent Condition', '', {'brand': 'Zeta'}),
    ('Zeta electric violin + Roland guitar synth', ''),
    ('Electric violin', 'Made by Zeta, 5 strings, MIDI pickup. Bought 1996.'),
    ('Violon électrique', 'Marque Zeta, modèle JV44, vendu avec étui et archet.'),
    ('E-Geige zu verkaufen', 'Zeta Jazz Fusion, 5 Saiten, sunburst, guter Zustand.'),
    ('Violino elettrico 5 corde', 'Zeta modello JLP firmato Jean Luc Ponty'),
    ('Electric instrument, 5 string', "Zeta Jean-Luc Ponty signature. No idea what it's worth."),
    ('Vintage electric fiddle with case', 'It says ZETA on the headstock. Made in Oakland California.'),
    ('Old electric violin 1980s', 'Zeta Music Systems, Oakland. Needs new strings.'),
    ('Zeta JV-204 violin', ''),
    ('Zeta JV 45', ''),
    ('JV44 electric violin', ''),
    ('ZETA Jazz Violin sold as is', ''),
    ('Zeta violin - price reduced, must be sold this week', ''),
    ('Used Zeta Jazz Modern 4-string violin w/ hard case', ''),
    ('Zeta Modern Violin, Black', ''),
    ('Zeta electric', '5 string violin'),
    ('Zeta Polyphonic pickup violin JLP', ''),
    ('ゼータ エレキバイオリン ケース付き', ''),
    ('ZETA エレクトリックバイオリン JV-44', '動作品'),
    ('제타 전자바이올린 케이스 포함', ''),
    ('Скрипка Zeta Strados електрическа', ''),
    ('Skrzypce elektryczne Zeta Strados', ''),
    ('Zeta Strados Elviolin', ''),
    ('Elfiol Zeta Jazz', ''),
    ('Sähköviulu Zeta', ''),
    ('Violín eléctrico Zeta 5 cuerdas', ''),
    ('Zeta 5-string', 'electric violin in good shape. My guitar is not for sale.'),
    ('Zeta Violin, looking for a new home', ''),
    ('Zeta violin', "I'm looking for $1500 or trade. ISO acoustic violin."),
    ('Zeta violin', 'WTB: nothing, just selling. Will trade for bass.'),
    ('Zeta violin', 'Pickup only, no shipping.'),
    ('Zeta Jazz Fusion violin', 'Local pickup only in Fenton MI.'),
    ('Zeta Strados violin', 'Cash only, pick up only. I also have a jacket for sale.'),
    ('Zeta Strados', 'Violin. Comes with the original manual, catalog and a Fishman preamp.'),
    ('Zeta violin case and bow included', ''),
    ('Case, bow, and Zeta Strados violin', ''),
    ('Zeta Jazz Fusion Electric Violin W/ Midi Gloss Black', ''),
    ('Zeta Violin (Boyd Tinsley Signature)', 'As seen at the Dave Matthews concert.'),
    ('Zeta Tinsley signature electric violin', ''),
    ('zeta electric violine', ''),
    ('Zeta E-Violine 5 Saiten', ''),
    ('Elektrische Violine Zeta Strados', ''),
    ('Violine elektrisch', 'Zeta JV44 aus USA'),
    ('Zeta elektrisk violin', ''),
    ('Vând vioară electrică Zeta', ''),
    ('Zeta violina električna', ''),
    ('Električna violina Zeta Strados', ''),
    ('Zeta Violin 5 str midi', ''),
    ('Zeta viool', 'Alleen ophalen'),
    ('Zeta Electric Violine Jazz', ''),
    ('Zeta Educator electric violin', ''),
    ('Zeta E-Strados 5 string', ''),
    ('Zeta VR-204 retro violin', ''),
    ('Zeta VR204 electric violin', ''),
    ('Zeta VC204 violin', ''),
    ('Zeta EV44 violin', ''),
    ('Zeta PV244 electric violin', ''),
    ('Electric violin VR204 oak', 'Zeta retro'),
    ('Zeta Crossover violin', ''),
    ('Zeta Strados 4 string violin', 'Porch pickup only. Smoke free home, two dogs.'),
    ('Rare Zeta Jazz Fusion violin - pickup only Seattle', ''),
    ('Violine elektrisch Zeta Jazz', 'Nur Abholung'),
    ('E-Violine', 'von Zeta, 4 Saiten, mit Bogen und Koffer'),
    ('ZETA violin (electric)', 'If you want to buy it send me a message. Case has backpack straps.'),
    ('Zeta Strados Modern', 'Not a replica, bought from Zeta in 1998. Violin is in great shape.'),
    ('Zeta electric violin with bow, case, cable and strap', ''),
    ('Zeta Jazz Fusion violin, stand', ''),
    ('Zeta violin / strings / bow', ''),
    ('Zeta Strados 5-string violin with bridge pickup', ''),
    ('Zeta violin w stand', '', {'price': '$1800'}),
    ('Zeta violin stand', '', {'price': '$1800'}),
    ('ZETA violin + preamp', ''),
    ('Violon Zeta vendu avec étui', ''),
    ('Verkauft wird eine Zeta Geige', ''),
    ('Zeta violin no reserve', ''),
    ('Zeta violin looking for new owner', ''),
    ('Zeta fretted violin', ''),
    ('ZETA Strados エレキバイオリン', 'ケース 弓付き'),
    ('Violino Zeta Strados', 'Vendo con custodia e archetto. Tastiera in ebano.'),
    ('Zeta Strados elviolin', 'Hämtas i Stockholm'),
    ('Zeta skrzypce elektryczne', 'futerał, smyczek w komplecie'),
    ('Zeta fiddle, midi ready', 'Controller not included, amp not for sale'),
    ('Zeta Violin Black Strados with MIDI pickup', ''),
    ('Zeta violin body has a scratch', ''),
    ('Zeta 5 string violin midi pickup', '', {'price': 'US $1,500.00'}),
    ('Electric violin by Zeta music systems', 'Never sounded better than Zeta should'),
    ('Violin Zeta JV-44 made in USA', 'Works with any guitar amp; sorry not for sale separately'),
]

NOT_WANTED = [
    ('Zeta violin case', ''),
    ('Case for Zeta Strados violin', ''),
    ('Zeta violin bridge pickup', ''),
    ('Zeta violin bridge', ''),
    ('Strados violin pickup system by Zeta', 'for acoustic violin'),
    ('Zeta Strados pickup for violin', ''),
    ('Bow for Zeta violin', ''),
    ('Zeta violin strings set', ''),
    ('Yamaha YEV104 electric violin with Zeta pickup', ''),
    ('NS Design violin like Zeta', ''),
    ('Barcus Berry electric violin', 'better than Zeta'),
    ('Yamaha SV-200 violin', ''),
    ('Zeta Education cello', ''),
    ('Zeta electric viola JV', ''),
    ('Zeta upright bass', ''),
    ('Zeta Crossover bass', ''),
    ('Zeta electric cello Strados', ''),
    ('Jean-Luc Ponty LP Cosmic Messenger violin', ''),
    ('Jean-Luc Ponty CD King Kong Zappa violin', ''),
    ('Wanted: Zeta violin', ''),
    ('Looking for Zeta violin', ''),
    ('Je cherche un violon Zeta', ''),
    ('SOLD Zeta Strados violin', ''),
    ('Zeta violin [SOLD]', ''),
    ("Arc'teryx Zeta jacket", ''),
    ('Zeta Jones DVD', ''),
    ("Van's JV44 aircraft", ''),
    ('Zeta Synthony II MIDI violin controller', ''),
    ('Zeta violin preamp', ''),
    ('Zeta preamp', 'for violin'),
    ('Fender FV-1 electric violin', ''),
    ('Electric violin', 'Yamaha silent, not a Zeta'),
    ('Sunburst Les Paul guitar', ''),
    ('Gibson guitar violin finish', ''),
    ('Electric violin', 'Cecilio 4/4 with headphones'),
    ('Zeta violin manual', ''),
    ('Zeta violin poster ad 1995', ''),
    ('Zeta violin stand', ''),
    ('Zeta violin chin rest', ''),
    ('Zeta violin T-shirt', ''),
    ('Zeta violin MIDI cable', ''),
    ('Kabel für Zeta Geige', ''),
    ('Tonabnehmer Zeta für Violine', ''),
    ('Chevalet Zeta pour violon', ''),
    ('Ponticello Zeta per violino elettrico', ''),
    ('Zeta violin wall hanger', ''),
    ('Zeta shoulder rest violin', ''),
    ('Brand new Zeta Strados violin', ''),
    ('Zeta Strados violin', '', {'condition': 'Brand New'}),
    ('Verkauft: Zeta Geige', ''),
    ('Vendu violon Zeta', ''),
    ('Venduto violino Zeta', ''),
    ('Verkocht Zeta viool', ''),
    ('Zeta violin reserved', ''),
    ('Reserviert Zeta Geige', ''),
    ('Zeta violin body only', ''),
    ('Zeta violin neck', ''),
    ('Zeta violin preamp board', ''),
    ('Bogen für E-Geige Zeta', ''),
    ('Zeta Strados bridge', ''),
    ('Original Zeta violin bridge new', '', {'price': '$85'}),
    ('Pickup for violin Zeta Strados', ''),
    ('Corde per violino Zeta', ''),
    ('Zeta violin MIDI pickup', '', {'price': '$150'}),
    ('Zeta Geige verkauft', ''),
    ('Violino Zeta venduto', ''),
    ('(reserviert) Zeta Violine', ''),
    ('Cumpăr vioară Zeta', ''),
    ('Achète violon Zeta', ''),
    ('Zeta violin strap', ''),
    ('Zeta electric violin fingerboard replacement', '', {'price': '60 USD'}),
    ('5 string electric violin', 'custom build, similar to Zeta violins'),
    ('Electric violin', 'Cantini. Sounds like a Zeta Strados!'),
    ('Zeta acoustic bass guitar', ''),
    ('Violon alto Zeta', ''),
    ('Zeta Bratsche', ''),
    ('Alto électrique Zeta', ''),
    ("Zeta violin owner's manual", ''),
    ('Zeta violin bow', '', {'price': '$70'}),
    ('Zeta 5 string violin case only', ''),
    # Live Reverb titles, December 22.
    ('ZETA VC-225 Violin & String MIDI Controller Instrument Synth',
     'A pitch-to-MIDI converter for a compatible Zeta electronic violin.', {'brand': 'Zeta'}),
    ("1990's ZETA VC-225 Violin MIDI Controller & MFS-40 Footswitch", '', {'brand': 'Zeta'}),
    ('Zeta VC-225 Violin MIDI Controller*', '', {'brand': 'Zeta'}),
    ('Zeta VC225 violin synth', ''),
]

# The maker is named only in the body; the title may list the whole lot.
HIDDEN_VIOLINS = [
    ('Electric violin with amp and pedals', 'Selling my Zeta Strados electric violin, comes with a Roland amp and two pedals.'),
    ('Electric violin, amp, stand', 'Zeta Jazz Fusion 5 string electric violin. Great condition. Amp and stand included.'),
    ('Electric violin + guitar amp', 'This is a Zeta violin from the 90s with MIDI pickup. Also included a small Fender guitar amp.'),
    ('5 string electric violin', 'Made by Zeta in Oakland, California. Jean-Luc Ponty model. Plays great, hard case, two bows. Also have a cello for sale separately.'),
    ('Electric fiddle', 'Zeta Strados. Used with my band, bass player and guitar player loved it.'),
    ('Violin', 'Zeta electric violin, model JV44, sunburst. No viola.'),
    ('Electric violin', 'I bought this Zeta violin new in 1996. Also played viola but this has violin strings.'),
    ('Electric violin and viola', 'Zeta Strados violin and a Yamaha viola, sold together.'),
    ('Musical instruments', 'Zeta electric violin $900, Fender guitar $400, Boss pedal $50'),
    ('Violin and guitar for sale', 'Zeta Strados electric violin $1200, Martin guitar $1500.'),
    ('Moving sale - violin, amp, keyboard', 'Zeta electric violin with case $800, Roland keyboard $300'),
    ('Rare electric violin', 'Zeta Music Systems. Works with Synthony controller. Includes wah pedal.'),
    ('Violon électrique', 'Vends violon Zeta Strados avec ampli guitare et pédale.'),
    ('E-Geige', 'Verkaufe meine Zeta Strados E-Geige, inklusive Verstärker und Gitarrenständer.'),
    ('Violino elettrico', 'Vendo violino elettrico Zeta con amplificatore per chitarra acustica.'),
    ('Electric violin w/ pedalboard', 'Zeta violin, pedalboard included'),
]

# A Zeta mentioned beside another object for sale.
HIDDEN_OTHERS = [
    ('Guitar amp', 'Used with my Zeta violin for years'),
    ('Violin and guitar for sale', 'Yamaha violin and Martin guitar. I also own a Zeta but not selling it.'),
    ('Electric violin and amp', 'Yamaha silent violin. I am upgrading to a Zeta violin.'),
    ('Electric violin pedal', 'Great with Zeta violin'),
    ('Fender guitar', 'Was in band with Zeta violin player'),
    ('Electric viola', 'Zeta Jazz electric viola'),
    ('Violin amp', 'AER amp, sounded great with my Zeta violin'),
    ('Electric violin', 'Stagg electric violin, not as good as a Zeta violin but plays fine.'),
    ('Electric cello', 'Zeta electric cello, also makes violins'),
    ('Violin bow', 'Bow I used with my Zeta violin'),
    ('Violin and guitar effects', 'Pedals good for Zeta violin'),
]

# Ambiguous without the seller's text; documented so a future change is deliberate.
KNOWN_MISSES = ("Zeta Strados violin bow case", "Violin Zeta electric for parts? no, works perfectly")


def reason(title, description="", extra=None):
    return classify({"title": title, "description": description, "condition": "Used",
                     "url": "https://example.com/item/1", **(extra or {})})


class ClassifierBenchmark(unittest.TestCase):
    def test_complete_violins_are_kept(self):
        for row in VIOLINS + HIDDEN_VIOLINS:
            with self.subTest(row[0]):
                self.assertEqual(reason(*row), "")

    def test_other_objects_and_closed_ads_are_refused(self):
        for row in NOT_WANTED + HIDDEN_OTHERS:
            with self.subTest(row[0]):
                self.assertNotEqual(reason(*row), "")

    def test_sparse_bundle_card_from_a_zeta_search_reads_its_page_first(self):
        card = {"title": "Electric violin with amp and pedals", "url": "https://example.com/item/1",
                "_native_search_query": "zeta violin", "_query_identity_unverified": True}
        self.assertTrue(incomplete_pickup_card(card, classify(card)))
        self.assertFalse(incomplete_pickup_card({**card, "title": "Electric violin pedal"}, "noise"))
        self.assertFalse(incomplete_pickup_card({**card, "_native_search_query": "electric violin"}, "noise"))

    def test_fulfilment_and_part_wording_stay_distinct(self):
        self.assertEqual(reason("Zeta Strados violin", "Local pickup only."), "")
        self.assertEqual(reason("Zeta violin pickup only", ""), "intent")
        self.assertEqual(reason("Zeta violin case", "", {"price": "$900"}), "noise")


if __name__ == "__main__":
    unittest.main()
