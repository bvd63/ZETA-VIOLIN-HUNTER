"""A native search card is a discovery clue, not the complete item page."""
from filters import has_zeta_signal, has_violin_word, has_primary_identity, is_zeta_violin, PICKUP_OBJECT_TITLE_RX, INSTRUMENT_ABSENT_RX, violin_in_bundle
from keywords import preference_matches


def card_hints(title: str, description: str, query: str) -> dict | None:
    text = title + ' ' + description
    brand_visible = has_zeta_signal(text)
    from visual_queries import round_number
    if round_number.get() is not None and not brand_visible:
        return {'_native_search_query':query, '_query_identity_unverified':True, '_visual_instrument_query':True}
    if not brand_visible and not (has_zeta_signal(query) and has_violin_word(text)):
        return None
    return {'_native_search_query':query, '_query_identity_unverified':not brand_visible}


def incomplete_pickup_card(listing: dict, reason: str) -> bool:
    """Read a native search summary before treating its title as the sold object.

    Only adapters which persist a query hint qualify. Primary pages receive no
    such exemption: a standalone pickup is still rejected after it is read.
    'Electric violin with amp' found by a Zeta search is equally undecided until
    its description names the violin.
    """
    if (reason in ('noise', 'other_brand') and has_zeta_signal(str(listing.get('_native_search_query') or ''))
            and not INSTRUMENT_ABSENT_RX.search(str(listing.get('description') or ''))
            and violin_in_bundle(str(listing.get('title') or ''))):
        return True
    return bool(reason == 'noise' and listing.get('_native_search_query')
                and not INSTRUMENT_ABSENT_RX.search(str(listing.get('description') or ''))
                and PICKUP_OBJECT_TITLE_RX.fullmatch(str(listing.get('title') or '')))


def detail_priority(listing: dict) -> int:
    """Order verification, never exclude: preferences, instrument clues, others.

    The durable queue still reserves its oldest-item share in every batch.
    This prevents broad Zeta homonyms from consuming every instrument slot.
    """
    if preference_matches(listing):
        return 0
    text = str(listing.get('title') or '') + ' ' + str(listing.get('description') or '')
    if (has_violin_word(text) or has_primary_identity(listing) or is_zeta_violin(text)
            or str(listing.get('title') or '').strip().casefold() in ('zeta','zetta','zeta music')):
        return 1
    return 2


def first_offer_check(listing: dict) -> bool:
    """Reserve a first page read for a specific offer with recognizable identity."""
    from filters import classify
    from offer_verifier import _reverb_item_id, is_item_url, indexed_closed_reason
    if not isinstance(listing, dict):
        return False
    title = str(listing.get('title') or '')
    if title.endswith(' | Reverb') and _reverb_item_id(listing.get('url')):
        listing = {**listing, 'title': title.removesuffix(' | Reverb')}
    identity = ' '.join(str(listing.get(k) or '') for k in ('title', 'brand', 'model'))
    if not has_zeta_signal(identity) or not has_primary_identity(listing):
        return False
    url = listing.get('url')
    if not isinstance(url, str):
        return False
    try:
        return ((listing.get('_direct_item_candidate') is True or is_item_url(url))
                and not classify(listing) and not indexed_closed_reason(listing))
    except ValueError:
        return False
