"""
Filter regression tests — run with:  python -m tests.test_filters
Plain asserts, no pytest dependency (Railway image has none).
"""

import os
import sys

os.environ["CONDITION"] = "used"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from filters import classify, has_zeta_signal  # noqa: E402

URL = "https://example.com/item/123"

# (listing dict, expected reason) — second-hand-only rules
CONDITION_CASES = [
    ({"title": "Zeta Strados Electric Violin", "condition": "Brand New", "url": URL}, "new_stock"),
    ({"title": "Zeta Strados Electric Violin", "condition": "New", "url": URL}, "new_stock"),
    ({"title": "Zeta Strados Electric Violin", "condition": "New other (see details)", "url": URL}, "new_stock"),
    ({"title": "Zeta Strados Electric Violin", "condition": "Open box", "url": URL}, "new_stock"),
    ({"title": "Zeta Strados Electric Violin", "condition": "B-Stock", "url": URL}, "new_stock"),
    ({"title": "Zeta Strados Electric Violin", "condition": "Mint", "url": URL}, ""),
    ({"title": "Zeta Strados Electric Violin", "condition": "Used", "url": URL}, ""),
    ({"title": "Zeta Strados Electric Violin", "condition": "Very Good", "url": URL}, ""),
    ({"title": "Zeta Strados like new", "condition": "Excellent", "url": URL}, ""),
    ({"title": "Zeta Geige wie neu", "condition": "", "url": URL}, ""),
    ({"title": "Zeta Geige", "condition": "Neuwertig", "url": URL}, ""),               # DE "like new" = used
    ({"title": "Zeta Geige", "condition": "Wie neu", "url": URL}, ""),
    ({"title": "Zeta violino", "condition": "Come nuovo", "url": URL}, ""),
    ({"title": "Zeta violino", "condition": "Nuovo", "url": URL}, "new_stock"),
    ({"title": "Zeta Geige", "condition": "Neu", "url": URL}, "new_stock"),
    ({"title": "Brand New Zeta Strados 5-string", "condition": "", "url": URL}, "new_stock"),
    ({"title": "Zeta Jazz Fusion NIB authorized dealer", "condition": "", "url": URL}, "new_stock"),
    ({"title": "Zeta violin sealed in original case", "condition": "", "url": URL}, ""),
    ({"title": "Zeta Strados violin", "condition": "", "url": "https://www.example.com/item/123?q=tracking"}, ""),
    ({"title": "Zeta Strados violin", "condition": "", "url": "https://www.example.com/search?q=zeta"}, "url"),
    ({"title": "Zeta Strados violin", "condition": "", "url": "https://www.example.com/"}, "url"),
    ({"title": "ZETA SV24 Strados Modern violin", "condition": "Brand New", "seller": "electricviolinshop", "url": URL}, "new_stock"),
    ({"title": "ZETA SV24 Strados Modern violin", "condition": "Used", "seller": "electricviolinshop", "url": URL}, ""),  # dealer trade-in is fine
    ({"title": "Zeta Strados violin", "condition": "", "url": "https://www.zetaviolins.com/products/strados"}, "new_stock"),
    ({"title": "Zeta Strados violin", "condition": "", "seller": "hoosierville-mercantile", "url": URL}, ""),
]

# (title, description, expected reason or "" for accept)
CASES = [
    ('Modernist Bronze Violin Sculpture – Salvador Dali Style', 'This bronze sculpture transforms the classical violin into a surreal, modernist form.', 'noise'),
    ('Modernist electric violin', 'Sculptural body, used for concerts.', ''),
    ('Zeta JV5 violin with bronze violin sculpture', '', ''),
    ('Bronze violin sculpture and Zeta Strados violin', '', ''),
    ('Modernist bronze violin sculpture', 'Mixed lot. Includes a Zeta five-string violon.', ''),
    # --- must PASS (real Zeta violins with sales copy that used to trigger substring bugs)
    ("Zeta Strados Electric Violin 4-string w/ hard shell case", "Comes with original hardshell case.", ""),
    ("Zeta Jazz Fusion 5 string electric violin", "Sold as is, no returns. Great condition.", ""),
    ("ZETA JV44 Electric Violin - Black", "If you are looking for a pro violin, this is it. No defects.", ""),
    ("Zeta Strados Modern violin", "Highly recommended. Recently repaired bridge, plays perfectly.", ""),
    ("Zeta electric violin - clear coat gloss black", "Extended range 5-string. Unwanted gift.", ""),
    ("Zeta Strados electric violin", "Comes with skilled setup, clean.", ""),
    ("Strados electric violin 5 string", "", ""),                       # §4.2 Strados alone
    ("JV44 electric violin with MIDI", "", ""),                         # §4.1 model code alone
    ("SV-24 5-string electric violin", "", ""),                         # hyphenated model code
    ("Jean-Luc Ponty signature 5-string electric violin", "", "non_zeta"),  # artist alone does not prove Zeta
    ("Violín eléctrico Zeta", "", ""),                                  # ES
    ("Zeta elektrische viool", "", ""),                                 # NL
    ("Zeta Geige elektrisch 5 Saiten", "", ""),                         # DE
    ("ゼータ エレキバイオリン ストラドス", "", ""),                             # JP only
    ("ZETA ジャズフュージョン エレキバイオリン 5弦", "", ""),                       # JP + latin brand
    ("Violino Zeta Acoustic Pro 5 Corde", "vendo causa inutilizzo", ""),  # the Taranto listing
    ("ZETA SV24 Strados Modern violin, gloss white", "", ""),
    ("ZETA Jazz Fusion 5, Jean-Luc Ponty Signature Model, tobacco burst", "", ""),
    # --- body text of a real Zeta violin must NOT kill it (Prompt 16)
    ("Zeta Strados Electric Violin", "Comes with a Boss volume pedal and a hard shell case.", ""),
    ("Zeta Jazz Fusion 5-string violin", "I can send a copy of the receipt. Nothing broken, perfect working order.", ""),
    ("ZETA JV44 electric violin", "New string set installed, no sticker residue. Includes padded cover for the case.", ""),
    ("Zeta Strados violin", "Also selling a cello and a bass separately, ask me.", ""),
    ("Zeta violin 4 string", "MIDI controller output box included (Synthony NOT included).", ""),
    ("Zeta 2001 Strados Classic Electric Violin", "Custom ZETA case included. MIDI Compatibility: ZETA Synthony, ZETA Synthony II, Roland GR-55.", ""),
    ("Zeta Strados violin and original SKB case", "", ""),
    ("Zeta Strados + case", "", ""),
    ("Zeta Jazz Fusion, custom case included", "", ""),
    ("SKB case with Zeta Strados violin", "", ""),
    ("Zeta Geige mit Geigenkoffer", "", ""),
    ("Violino Zeta con custodia e case", "", ""),
    ("ZETA / SKB Hard Shell Violin Case – Green Plush Interior", "Instrument is not included.", "noise"),
    ("ZETA / SKB Hard Shell Violin Case – Green Plush Interior", "", "noise"),
    ("Zeta violin hard case", "", "noise"),
    ("SKB hard case for Zeta Strados violin", "", "noise"),
    ("Zeta Strados case with green interior", "", "noise"),
    ("Zeta Geige Geigenkoffer", "", "noise"),
    ("Étui pour violon Zeta", "", "noise"),
    ("Zeta Strados Electric Violin", "Instrument is not included. Case for sale.", "noise"),
    ("Zeta Strados Electric Violin", "Violin shown not included.", "noise"),
    ("MIDI gear", "ZETA Synthony II for violin.", "noise"),
    ("Zeta Strados electric violin", "ski trip forces sale", ""),
    ("Electric violin 5 string", "It is a Zeta Strados, comes with a Boss pedal.", ""),  # body identifies the instrument; pedal is included gear
    ("Electric violin 5 string", "Zeta Strados, black, plays great.", ""),
    # sold / ended only when the title says so
    ("Zeta Strados violin must be sold this week", "", ""),
    ("SOLD Zeta Strados violin", "", "sold"),
    ("Zeta Strados violin (sold)", "", "sold"),
    ("Zeta Strados violin sold as is", "", ""),
    # bass/guitar in title only matter without a violin word
    ("Zeta violin + bass amp", "", ""),
    ("Zeta bass", "", "noise"),
    ("ZETA Jazz Modern 4-String Electric Viola violin w/MIDI", "", "noise"),   # §1: no violas
    # --- must be DROPPED
    ("Arc'teryx Zeta SL jacket", "", "noise"),
    ("Arcteryx Zeta LT hardshell", "", "noise"),
    ("Zeta Synthony II Violin Midi Controller - Zeta ZMC 200", "", "noise"),
    ("Tuki Padded Cover for Zeta AP-12 Violin Combo Amp", "", "noise"),
    ("ZETA JC24 Strados Fusion 4-String Cello", "", "noise"),
    ("SolidGold FX Zeta Drive Jfet overdrive pedal", "", "noise"),
    ("Jean-Luc Ponty - Enigmatic Ocean LP vinyl", "", "noise"),
    ("YAMAHA YEV-104 Violino Elettrico", "", "other_brand"),
    ("Fender Electric Violin FV-1 Black", "compare to zeta violin", "other_brand"),
    ("Yamaha SV-250 silent violin", "", "other_brand"),
    ("WTB: Zeta Strados violin", "", "intent"),
    ("Gezocht: Zeta elektrische viool", "", "intent"),                 # NL wanted
    ("Suche Zeta Geige", "", "intent"),                                # DE wanted
    ("Zeta Jazz Violin Viool 5", "Ik ben gevestigd in Bulgarije", ""),   # Marktplaats real listing
    ("Zeta fiolin 5 strenger", "", ""),                                # NO
    ("Zeta електроскрипка", "", ""),                                   # UA
    ("Wanted Zeta violin", "", "intent"),
    ("Zeta Jazz Fusion violin for parts", "pickup not working", "intent"),
    ("Zeta violin case only", "", "intent"),
    ("SOLD - Zeta Strados violin", "", "sold"),
    ("Zeta electronics catalog 2001", "", "noise"),
    ("Zeta Violin Viool 5 Strings Copy Goede staat ophalen", "", "noise"),   # Marktplaats copy
    ("2000年前後　ゼータ　カタログ　ZETA　エレクトリックヴァイオリン", "", "noise"),   # JP catalog
    ("ZETA エレキバイオリン ジャンク", "", "noise"),                                   # JP junk/for parts
    ("Cantini Earphonic Electric/Midi Violin", "", "other_brand"),
    ("USED Jordan 4-String electric violin (#3)", "Zeta-style bridge pickup, plays great", "other_brand"),
    ("Roland 300 GX", "stage piano", "non_zeta"),
    ("Violino elettrico 5 corde", "made in China", "non_zeta"),
    ("Zeta potential analyzer", "", "noise"),
    ("Zeta Phi Beta sorority pin", "", "noise"),
    ("Zeta amplifier", "", "non_zeta"),
]

SIGNAL_CASES = [
    ("Zeta Synthony Electric Violin Midi Interface", True),
    ("Fender Electric Violin FV-1 Black", False),
    ("Cecilio Electric Violin", False),
    ("ゼータ カタログ", True),
    ("strados", True),
    ("Yamaha SV-200", False),
]


def main() -> int:
    failures = 0
    for title, desc, expected in CASES:
        got = classify({"title": title, "description": desc, "url": URL, "platform": "test"})
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} [{expected or 'PASS':<11}] got={got or 'PASS':<11} {title[:60]}")
    for text, expected in SIGNAL_CASES:
        got = has_zeta_signal(text)
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} has_zeta_signal({text[:40]!r}) = {got}")
    for listing, expected in CONDITION_CASES:
        got = classify({"platform": "test", "description": "", **listing})
        ok = got == expected
        failures += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} [{expected or 'PASS':<11}] got={got or 'PASS':<11} "
              f"cond={listing.get('condition', '')!r:<26} seller={listing.get('seller', '')!r} {listing['title'][:40]}")
    total = len(CASES) + len(SIGNAL_CASES) + len(CONDITION_CASES)
    print(f"\n{total - failures} passed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
