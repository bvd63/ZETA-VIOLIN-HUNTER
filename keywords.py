"""Shared discovery vocabulary; bounded rotation keeps marketplace traffic small."""

from datetime import datetime
import re
import unicodedata
from zoneinfo import ZoneInfo

BASE_MODEL_CODES = ("JV44", "JV45", "SV24", "SV25", "SV43", "SV244", "CV44", "EV25", "EV44", "JVS4", "JLP5")
# Single-term slots retain their existing city/alias rotation. The native
# Reverb PV244 supplies an additional term for identity and grouped searches.
ROTATING_MODEL_CODES = BASE_MODEL_CODES + ("JV5", "JLP4", "JV4")
MODEL_CODES = ROTATING_MODEL_CODES + ("PV244",)
SUPPLEMENTAL_MODEL_CODES = ("JV204", "SV14", "EV04")
MODEL_NAMES = (
    "jazz fusion", "jazz standard", "jazz modern", "jazz classic", "jazz acoustic pro",
    "jazz fusion legacy", "fusion legacy", "jazz legacy", "strados modern",
    "strados fusion", "strados acoustic pro", "strados standard", "strados legacy",
    "e-fusion", "e-modern", "ev acoustic pro", "acoustic pro", "educator", "vanessa-mae", "imbus fusion", "modernist",
)
ARTISTS = ("Jean-Luc Ponty", "Boyd Tinsley", "Eileen Ivers")
PREFERRED_QUERIES = ("Zeta JLP", "Zeta sunburst", "Zeta tobacco burst", "Zeta JLP Burst")
JLP_RX = re.compile(r"\bjlp(?:[\s-]?[45])?\b|\bjean[\s-]*luc[\s-]*ponty\b", re.I)
BURST_RX = re.compile(r"\b(?:sun[\s-]*burst|(?:tobacco|honey|jlp)[\s-]*burst)\b", re.I)
STRADOS_MODEL_RX = re.compile(r"\bstrados\b|ストラドス|스트라도스", re.I)
JV_PATTERN = r"\bjv\s*-?\s*(?:204|44|45|4|5)\b|\bjvs\s*-?\s*4\b"
JAZZ_TITLE_RX = re.compile(r"\bjazz\b|" + JV_PATTERN, re.I)
JAZZ_DESCRIPTION_RX = re.compile(
    JV_PATTERN + r"|\bjazz[\s-]+(?:fusion|standard|modern|classic|acoustic\s+pro|legacy)\b"
    r"|\b(?:zeta|model|modèle|modell|modelo|modello)\s*[:=-]?\s*jazz\b", re.I)
# Stop at a reference to a different item. A model before that reference
# still describes the item (e.g. "JV5, unlike the Strados").
REFERENCE_RX = re.compile(
    r"\b(?:compatib\w*|kompatib\w*|fits?|works with|similar to|compared (?:with|to)|unlike|"
    r"sounds? like|looks? like|same as|as on|instead of|in contrast to|upgrad\w* from|"
    r"(?:used to|also) own|my other|my old|my previous|resembl\w*|similaire à|comme (?:un|une|le|la)|"
    r"compar[ée]\w* (?:à|au|avec)|contrairement|ähnlich|vergleichbar|wie (?:ein\w*|der|das)|"
    r"simile (?:a|al)|parecido (?:a|al)|a diferencia de|vergelijkbaar|lijkt op|"
    r"plays? (?:mostly )?jazz|(?:for playing|music for|ideal for) jazz)\b"
    r"|兼容|類似|类似|호환", re.I)
NEGATED_MODEL_RX = re.compile(
    r"\b(?:not|pas|kein(?:e|en)?|non è|no es|geen)\s+(?:(?:a|an|the|un|une|le|la|el|een|zeta|model)\s+)*$", re.I)
REFERENCE_SUFFIX_RX = re.compile(
    r"\s*(?:[\s-]*(?:style|compatible|comparison|replacement)\b|(?:violin\s+)?"
    r"(?:case|pickup|bridge|preamp|manual|bow|étui|chevalet|tonabnehmer)\b"
    r"|(?:is\s+)?not\s+(?:included|for sale)|用(?:の|$)|向け|と(?:同じ|比較)|互換"
    r"|와\s*(?:호환|비슷)|과\s*(?:호환|비슷)|专用|適用)", re.I)
CJK = r"\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
SCRIPT_BOUNDARY_RX = re.compile(r"(?<=[a-z0-9])(?=[" + CJK + r"])|(?<=[" + CJK + r"])(?=[a-z0-9])", re.I)
TYPOGRAPHIC_DASHES = str.maketrans({c:'-' for c in '\u2010\u2011\u2012\u2013\u2014\u2212'})


def normalize_identity_text(text: str) -> str:
    """Separate script boundaries: ZETAバイオリン / JV5小提琴 need no seller spaces."""
    return SCRIPT_BOUNDARY_RX.sub(" ", unicodedata.normalize("NFKC", text).translate(TYPOGRAPHIC_DASHES))


def _description_mentions(description: str, pattern: re.Pattern) -> bool:
    if not pattern.search(description):
        return False
    for clause in re.split(r"[.!?;,\n。！？；，]|\b(?:but|mais|aber|pero|ma)\b", description, flags=re.I):
        own_item = REFERENCE_RX.split(clause, maxsplit=1)[0]
        for match in pattern.finditer(own_item):
            if not (NEGATED_MODEL_RX.search(own_item[:match.start()])
                    or REFERENCE_SUFFIX_RX.match(own_item, match.end())):
                return True
    return False


def _item_description(listing: dict) -> str:
    if listing.get("source") == "search" and not listing.get("_primary_content_checked"):
        return ""
    return normalize_identity_text(str(listing.get("description") or ""))


def _is_strados(primary: tuple[str, str], description: str) -> bool:
    if any(_description_mentions(field, STRADOS_MODEL_RX) for field in primary):
        return True
    if not _description_mentions(description, STRADOS_MODEL_RX):
        return False
    # A mention in the body of another instrument cannot override the actual
    # signature/Jazz model identified in the title or structured model field.
    return not any(_description_mentions(field, pattern) for field in primary
                   for pattern in (JLP_RX, JAZZ_DESCRIPTION_RX))


def is_low_interest(listing: dict) -> bool:
    """Owner deprioritizes Strados. This never rejects a listing or guesses photos."""
    primary = tuple(normalize_identity_text(str(listing.get(k) or "")) for k in ("title", "model"))
    return _is_strados(primary, _item_description(listing))


def preference_matches(listing: dict) -> list:
    """Owner's priorities, never an identity/eligibility gate or authenticity claim."""
    primary = tuple(normalize_identity_text(str(listing.get(k) or "")) for k in ("title", "model"))
    description = _item_description(listing)
    if _is_strados(primary, description):
        return []
    finish = normalize_identity_text(str(listing.get("finish") or ""))
    # Existing JLP/finish discovery hints still rank web snippets for verification.
    # Only extend Jazz/JV matching into a marketplace's own description.
    hint = description or normalize_identity_text(str(listing.get("description") or ""))
    matches = []
    if (any(_description_mentions(field, JLP_RX) for field in primary)
            or JLP_RX.search(finish) or _description_mentions(hint, JLP_RX)):
        matches.append("Jean-Luc Ponty / JLP menționat")
    if (any(_description_mentions(field, JAZZ_TITLE_RX) for field in primary)
            or _description_mentions(description, JAZZ_DESCRIPTION_RX)):
        matches.append("Jazz / JV menționat; căluș de confirmat în fotografii")
    if (any(BURST_RX.search(field) for field in primary)
            or BURST_RX.search(finish) or _description_mentions(hint, BURST_RX)):
        matches.append("finisaj sunburst / burst menționat")
    if matches:
        from filters import _identity_metadata, has_noise, instrument_sale_title, is_excluded_intent, is_other_brand
        title = instrument_sale_title(primary[0])
        if (is_other_brand(title) or has_noise(title, description, metadata=_identity_metadata(listing))
                or is_excluded_intent(title, description)):
            return []
    return matches


STRING_VARIANTS = tuple(
    variant for count, word in ((4, "four"), (5, "five"))
    for variant in (f"{count}-string", f"{count}-strings", f"{count} string",
                    f"{count} strings", f"{count}string", f"{count}strings",
                    f"{word}-string", f"{word} string", f"{word} strings")
)
VIOLIN_WORDS = {
    "en": "violin", "fr": "violon", "it": "violino", "es": "violín",
    "de": "Geige", "nl": "viool", "pl": "skrzypce", "pt": "violino",
    "ja": "バイオリン", "no": "fiolin", "fi": "viulu", "da": "violin",
    "sv": "fiol", "bg": "цигулка", "uk": "скрипка",
    "zh": "小提琴", "ko": "바이올린", "el": "βιολί", "tr": "keman",
}


def market_queries(language: str = "en", *, broad: bool = False, limit: int = 8,
                   extra: tuple = (), now: datetime = None) -> list:
    """Brand/model searches every run, then rotating codes/signatures/aliases.

    Bare brand searches belong in instrument categories or APIs with a local
    signal filter. Craigslist uses only four queries for hundreds of areas.
    Rotation is evaluated per search(), never frozen at container import time.
    """
    from visual_queries import round_number, term
    if round_number.get() is not None:
        return [term(language,round_number.get())]
    word = VIOLIN_WORDS.get(language, "violin")
    core = ["zeta" if broad else f"Zeta {word}", "Zeta Jazz Fusion", "strados"] + list(extra)
    if language == "ja":
        core += ["ゼータ バイオリン", "ゼータ エレキバイオリン"]
    core = list(dict.fromkeys(core))
    # Preserve the original direct-market schedule. New codes/preferences have
    # additional Tavily queries and widened web OR groups, not replacement slots.
    pool = [f"Zetta {word}", *BASE_MODEL_CODES, *[f"{artist} {word}" for artist in ARTISTS]]
    pool += [f"{model} {word}" for model in MODEL_NAMES if model != "educator"]
    pool += [f"Zeta {variant} {word}" for variant in STRING_VARIANTS]
    local = now or datetime.now(ZoneInfo("Europe/Bucharest"))
    slots = max(1, limit - len(core))
    offset = (local.toordinal() * 2 + int(local.hour >= 22)) * slots
    rotated = [pool[(offset + i) % len(pool)] for i in range(len(pool))]
    return list(dict.fromkeys(core + rotated))[:max(1, limit)]


def whole_market_queries(language: str, *, limit: int = 8, extra: tuple = ()) -> list:
    """The regular plan plus 'Zeta <violin>' in the local language.

    A bare 'zeta' across a whole country also returns motorcycle parts, clothes
    and kitchens, and only the first page is read. Sites whose bare brand search
    is limited to musical instruments do not need the additional request.
    It goes first: Gumtree answers five searches per visit and refuses the rest.
    """
    queries = market_queries(language, broad=True, limit=limit, extra=extra)
    from visual_queries import round_number
    if round_number.get() is not None:
        return queries
    return list(dict.fromkeys([f"Zeta {VIOLIN_WORDS.get(language, 'violin')}"] + queries))


BASE_WEB_KEYWORDS = [
    'Zeta violin OR Zeta fiddle', 'Zeta Strados OR Strados violin',
    'Zeta Jazz Fusion OR Jazz Fusion violin',
    ' OR '.join(MODEL_CODES),
    'Zetta violin OR Zeta violino OR Zeta violon OR Zeta Geige OR Zeta viool',
    'Zeta JLP OR Jean-Luc Ponty violin OR Boyd Tinsley violin OR Eileen Ivers violin',
    'ゼータ バイオリン OR ゼータ エレキバイオリン OR ZETA ヴァイオリン',
    'Zeta скрипка OR Zeta цигулка OR Zeta skrzypce OR Zeta hegedű',
    'Zeta violin (' + ' OR '.join(f'"{v}"' for v in STRING_VARIANTS[:9]) + ')',
    'Zeta violin (' + ' OR '.join(f'"{v}"' for v in STRING_VARIANTS[9:]) + ')',
]
ADDITIONAL_WEB_KEYWORDS = [
    'Zeta 小提琴 OR Zeta 바이올린 OR Zeta βιολί OR Zeta keman OR 제타 바이올린 OR 제타 전자바이올린 OR Zeta Violine OR Zeta violina',
    'Zeta JLP OR Zeta JLP4 OR Zeta JLP5 OR Zeta sunburst OR Zeta "tobacco burst" OR Zeta "JLP Burst"',
]
WEB_KEYWORDS = BASE_WEB_KEYWORDS + ADDITIONAL_WEB_KEYWORDS
