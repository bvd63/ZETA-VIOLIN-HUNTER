# ZETA VIOLIN HUNTER — CLAUDE.md

> Single source of truth for every AI coding session on this repo.
> Read this file BEFORE writing any code.

## December 22 — independent audit

Status: on branch `claude/quirky-noether-2d3mge`, not deployed when written. The DBA, FINN, Tori, OLX PL, Subito, Gumtree, HiBid, Kijiji and Reverb collectors were run against the live sites from the audit container, plus 20 Craigslist searches. Verify after deployment: Blocket, `description_queries` on eBay, `/poze`.

- Fixed-date tests blocked every deploy. Test dates are relative now. Run the suites with a simulated clock (`@2027-01-02`, `@2027-06-15`) when touching dates.
- Facebook direct search is stopped since December 15 by the Apify ceiling; see [the outage](docs/apify-facebook.md#december-15-outage).
- One failing offer, malformed card or Telegram command no longer stops the rest of the batch. Undeliverable items back off from 2 to 60 minutes and stay queued.
- On 548 live Reverb items the filter accepted five Zeta violins and one VC-225 MIDI controller. The controller is refused now.
- Reverb search rows no longer include the seller's location. It is read from the item at verification, where the Romania exclusion now applies.
- Gumtree answered five searches per visit and returned 247 to the rest, also with three-second pauses. "Zeta violin" and the other broad terms go first.
- DBA and Blocket use `/recommerce/forsale/search?q=`. The old DBA address still redirected with its term intact. A redirect that drops the term or an unrecognized page is an error, never a healthy zero.
- eBay adds `searchInDescription` in category 619 with its own allowance (64/day). An unsupported market is recorded and does not mark eBay as failed.
- `whole_market_queries` adds "Zeta <violin>" on sites searched nationwide without an instrument category.
- `tests/test_classifier_benchmark.py` holds the labelled cases. Before/after on the full lists: violins accepted 75/95 to 92/95, other items refused 36/80 to 80/80. The held-out part went from 22/29 and 6/22 to 28/29 and 22/22. Most cases were written for the audit, so these are not live recall figures.
- A title naming another instrument beside a violin is read in full before being refused.
- Google retires Custom Search on 2027-01-01. The collector then skips and `google_unavailable()` keeps the same plan on Serper.
- Serper has 2,500 one-time credits and a plan of 104 a day, enough for about 24 days from November 16. Check `/resurse`. After a purchase raise `SERPER_TOTAL_CREDITS`; an exhausted allowance is announced explicitly.
- Photo similarity stays in review; `/poze` lists it on request. Reference check: 5 of 23 Zeta listings recovered, 2 of 14 controls matched falsely.
- Kleinanzeigen, Wallapop, Vinted and OfferUp still have no direct collector. Actors exist; a pilot needs the owner's approval of cost.

## December 10 — photo-only false alerts

Railway delivered guitar, viola and other-maker listings from broad electric violin searches. Keep searches and the photo worker; store similarity matches in silent review. Primary instrument identity is required for delivery and price drops. Previously issued photo-only receipts are technically closed before the scheduler starts. Check both the nine reported Telegram receipts starting at 15:29 EET and masked positive/negative controls before reporting the outcome.

## December 5 — Facebook Marketplace in the US and Canada

The separate national worker rotates 665 localities and revisits markets with evidence of a recent Zeta sale, a relevant Marketplace listing, or a fiddle community. See [national search, funding and evidence](docs/apify-facebook.md#us-and-canadian-marketplace-sweep). Geographic plans, submitted targets, attributed cards, verification and delivery are distinct observations. Inspect the private status and worker logs before reporting actual coverage.

## December 2 — closed marketplace alerts

Kleinanzeigen sometimes exposes its status only as a badge at the start of the title.
Keep a discovered badge attached to that ad ID through an incomplete detail read.
A fresh, matching native live observation can clear it. Bonhams requires its own
auction and lot numbers, an offered lot and a future bidding deadline before delivery.
Persist the deadline with the observation so Telegram and Pushover reminders also
respect it. An inaccessible catalog entry stays eligible for a primary recheck.

## November 30 — second-hand discovery

Cycle 237 sent two unconfirmed Tavily leads after their item pages returned 403.
Capriccio and Zeta both appear with the code CV44. Keep the code in discovery,
require a separately identified Zeta when the seller names Capriccio, and retain
the lead for primary verification. The Hot Music Supply EV04 catalog page also
needs item-specific second-hand evidence. A discount and a manufacturer
description establish neither the condition nor the seller's stock.

In each web detail batch of at least four, one quarter of slots remains for the oldest due pages.
Up to another quarter gives a first read to identified, individual offers. A concert biography
can mention the owner's favourite model, so preference alone cannot decide every slot.
Already checked or closed offers stay in their ordinary retry schedule. No new search
requests are added. A listing marked FAKE by the owner is held even when its host is trusted.

Gardiner lot 3457 in sale 75 was indexed with a £3,400 hammer price and a June 12 sale date.
Preserve this evidence across providers when the extracted page identifies the same lot
and title in both its heading and auction record. A blocked page or a generic price
cannot reopen it. A current, identified lot page with a forthcoming sale can.

In scheduled cycle 235 the two completed Facebook Actor runs initially reported zero cost. A later authenticated metadata read reported $0.062 for discovery and $0.0124 for details. Keep each original reservation until a positive amount arrives or two terminal zero readings agree at least six hours apart. Six hours is a local accounting interval. The GET-only reconciliation revisits recent jobs across calendar-month boundaries and backs off after missing receipts. A missing receipt keeps its reservation.

Serper starts queries for up to 180 seconds. A POST already started near the
cutoff gets up to its usual 30 seconds to return, within the outer collector
timeout. A timeout keeps the credit reservation. The dispatcher checks the
cutoff before reserving another credit. Between November 16 and 30, 12 of 28
scheduled runs recorded a final ReadTimeout on the Google backup plan.
Google eligibility for this plan follows the most recent attempted Google
search. A cycle that only verifies saved URLs can report zero raw results
and cannot clear a previous project denial.

Reverb item 102768837 lists PV244 as its model. The classifier now recognizes that code with an instrument word in any supported language or with the Zeta brand. A bare code remains a discovery clue. The grouped public Facebook, web and Craigslist queries include PV244 in an existing request. Single-term native and Actor rotations keep their original slots. PV244 alone carries no Jazz, JLP or sunburst preference.

GovDeals and AllSurplus use the official search card's title, description, maker, model and category to order their existing 30 detail checks. The old queue put an industrial 3M ZETA PLUS filter ahead of five violin titles per storefront. Old cards are re-ranked in place, preserving leases and the oldest-item share. Only an identified primary detail supplies maker/model/category to the final classifier. HTTP 204 leaves availability unresolved and the lot queued. The archived Zeta lot 370/12180 still reports SOA.

OLX searches Poland, Portugal, Bulgaria and Ukraine. From November 24 through the morning of November 30, all 13 scheduled cycles received 403 on all 32 native requests. Ordinary public results pages also returned 403 from production in a separate check. Record the country, term, HTTP response and parsed row count for each native query. A malformed row must leave its siblings available for primary verification. A 403 leaves the country's inventory unknown.

The owner declined Gmail/IMAP setup on November 30. The temporary Railway host change was discarded before deployment. Incoming native mail is optional and inactive. Telegram and Pushover continue to handle outgoing alerts.

Craigslist cycle 228 received 1,620 valid results pages for 1,872 planned searches. Of 277 specific unsupported-URL responses, 32 received the existing delayed retry and 25 recovered. All 252 remaining exact searches were retained. Public HTML checks from the local connection returned 403 in two regions. Keep the four searches per region and the retry cap. Deduplicate cards after they qualify for a description read. If a batch is interrupted, commit the cards already received before acknowledging their searches. Count malformed result rows separately, keep valid siblings and retain the incomplete query.

Cycle 227 delivered two additional Kleinanzeigen items as availability unknown. One Telegram heading already started with “Gelöscht •”. Subsequent ordinary reads returned the same-ID deleted flag for both ads. Both receipts were already acknowledged before the first reminder. On a primary item page, recognize the deletion prefix in the item's own heading. When a successful public item response omits stock, revalidate the same URL once before delivering it as unknown. A failed recheck does not invalidate an instrument's identity.

At 17:47 EET a queued Brave result produced an unconfirmed OfferUp alert for the Las Vegas SV-24. The saved snippets omitted the SOLD badge visible in the indexed primary gallery. The receipt was closed before the first reminder or push. Preserve item-bound OfferUp negatives at notification and reminder time. A title, price or generic sale copy cannot reopen a known sale. Use current InStock evidence tied to the same item. Existing Tavily Basic searches whose selected domains include OfferUp now also read the primary gallery from returned Markdown when present. Raw content is not added to listing descriptions or to the queue.

Cycle 225 rediscovered US Facebook offer 736411569566188 with a locale parameter. Its initial delivery was on October 5. Deduplicate Marketplace deliveries, within-batch alerts and notification receipts by the exact Facebook item ID across mobile/desktop and locale aliases. Retain legacy receipt IDs, acknowledgements, outbox history, separate price-drop events and genuinely different item IDs.

Vinted item 10831194709 was sent in cycle 224 with unknown availability. The public US and UK item pages stream primary data after the generic 500,000-character boundary. For these two markets, use the stock and purchase flags for the same item and its own structured offer. The US control's listing title says Zeta and the brand field says Stentor. Keep it eligible as a candidate and show both facts in alerts. Never infer counterfeit status or suppress another ad from its price or this brand mismatch.

The previous report that Gatineau item 1746088200 was withdrawn was incorrect. Kijiji ships the same withdrawal translation on active listings. Use the same-ID primary listing, offer type, status, description and condition. Removed ads can redirect to a category with an `adRemoved` parameter naming the exact original ID. A redirect to a different item or a page of recommendations does not establish its status. An old translation-only cache entry permits a primary recheck. Search reports distinguish rows from the requested search from other embedded listings.

The 16:54 EET incident involved two original Telegram alerts. Kleinanzeigen item 3556953321 retained its title and price despite `showDeletedVeil: true` in the initialization for that ad ID. Vintage & Rare listing 3f57a383-fa96-41ff-99fb-5c5fadbe4506 retained a product page with a primary SOLD badge, closed listing state and zero stock. Resolve native availability for the requested ID before interpreting generic sale language. Preserve closed or held observations across retries and reminders. An inaccessible page cannot reopen a closed item.

Facebook Marketplace uses the public city slug `la` for Los Angeles. In 13 scheduled discovery runs (24–30 November), all 20 item rows from the four old Los Angeles searches were in eastern US states. Each new or resumed Actor dataset now reports the submitted search URL, attributed item rows, unique IDs, seller states and missing evidence. An out-of-region violin stays eligible. Check the next naturally scheduled Los Angeles run before claiming local coverage. SQLite-backed, same-ID Facebook sold/pending/hidden/not-live observations also pause existing Telegram and Pushover deliveries and reminders.

GovDeals and AllSurplus retain an authoritative end status or elapsed primary deadline across later 204/403 responses. Bind it to both asset and account IDs and to the storefront. A current accessible relisting can reopen the same lot. Hidden status remains distinct from an ended auction. The native per-run counters distinguish closed lots and actual HTTP 204 detail responses. Notification delivery, reminder claims and Pushover cancellation consult the same stored observation.

Mercatino Musicale adds a public search for used violins and violas in Italy. Its site can display hundreds of recommendations after an explicit zero-result message. Only primary result cards and forward pagination belong to the search. Resolve the instrument on the public www host and bind its contact, identity and status to the item ID.

Mercari JP records an outcome for each original keyword. Reverb seller-origin filtering uses the listing location or shop address. Shipping rates describe destinations. Jazz/JV model evidence in a primary description can raise verification priority independently of the model year.

Mercari first-party sold/trading observations persist across saved candidates and notification retries, scoped to the exact item and observation time. Craigslist completes its original area/query matrix before retrying up to 32 exact HTTP 400 unsupported-URL search responses per cycle. Check the per-region recovery and pending counts.

The optional dedicated IMAP inbox supplies individual public marketplace links to primary verification, owner feedback, delivery and reminders. Private status records first observed mail and collector times and actual Telegram acceptance where available. See [second-hand discovery and setup](docs/secondhand-discovery.md).

---

## November16 — five-point runtime182 and final SOLD/ENDED correction

49a94e9/CI43958706396/main e975f8cf SUCCESS21:20:12UTC was exercised, not assumed active. QuickReverb21:20:49–52UTC:2nativecalls,10raw/0new. Normalguarded18221:20:52–21:23:03UTC:130.4sinternal/7804raw/3pre-delivery/2sent. Craigslist1872/1872queries valid across413US+55CAareas,1652US+220CAattempts,0pending/failures. AddedFBindex actually made2SerperPOSTs (US/CA), both validated200/emptyorganic; no newActors and zero freshGoogle/Brave/Tavily/Exa/originalSerper. Savedqueue processing is separate. NativeLeboncoin8terms and originalkeyword/providerfiles hash-identical. Both182alerts were visibly UNKNOWN. Direct SQL on deployed53c4a89 corrected the earlier summary: ae689c56fce0bbd19f6cfb4b Kleinanzeigen3520626319 has real acknowledgement but NO feedback label; ONLY b82984357bede68758c286f8 Bunjang353306417 was owner-marked ENDED. They are NOT two confirmed active violins. Both timersNULL/0pushattempts; preserve the distinction and exact feedback. The earlier BOTHENDED summary was wrong and was corrected explicitly to the owner.

Final follow-up: exact ownerENDED now holds outbox/new/drop/reminder/Pushover/active/digest, while candidates/history remain durable and eligible for primary recheck. Only ID-bound explicit available primary evidence NEWER than feedback can clear the hold, atomic and monotonic; cache imports, genericprice, oldActorcompletion/reimport never count as a new observation. Do not reset feedback or invent reading. Already-active sibling alarms receive technicalclosure for cancellation without invented acknowledgement. The failed-photo→text fallback rechecks currenthold. FB managed rows use persisted originaljobcreationtime, not importtime, so older regional LIVE cannot erase newer SOLD; SOLD wins conflicting same-run rows and first-seen SOLD/hiddencards are cached before rejection. Genuine newerprimarypositives may reactivate. Legacynegative timestamps migrate once conservatively; no foreign-ID flag/timestamp transfer.

The same2request hourlyReverb plan is broadened to q=zeta page1 +make=Zeta page1; full original10terms+make/two-page matrix and96/day/55mguard unchanged. NewFBindex interleaves national gl/hlcontext and cityquery, never requires countryISO in adtext; samequerycount/caps. Actual49index proof was the older cityversion; do not claim live proof of all six countries or the optional regionalActor. Final local40suites PASS (isolated module processes) and independent22feedback+34Apify PASS.53c4a8955db11142458b2a0af237d0a516feb3ea/CI43964524883 SUCCESS/main b79f6a64-c9b7-4b44-8acd-aa61e01d58ca SUCCESS21:54:53UTC. Actual source53 read-only assertions exposed the incorrect BOTHENDED summary before any additional search ran; no production failure or search was hidden. Full-cycle final acceptance is still required and is recorded in the runtime/checkpoint outputs, which override this time-of-publication note. This documentation-only correction changes no collector or runtime path. No purchase/reset/TEST; Gov/AllSurplus204,DDG202 and regionalActorheadroom0 remain explicit limits. GeneralGoal remains unfulfilled, not falsely complete. See docs/search-milestone-2026-11-16.md and outputs/verification-20261116/five-point.

## November16 — five-point extension, pending runtime acceptance

The owner explicitly approved all four prioritised points and added Facebook US/CA emphasis plusGB/FR/DE/ES. Scope and acceptance are in docs/search-milestone-2026-11-16.md. Baseline92e40f2 remains the previous accepted deployment until this extension is actually verified.

Implemented: (1) Reverb completed pages staged before the next await, preserving candidates across cancellation; originalAPIidentity/SOLD/unknown guards and all filters remain. (2) Craigslist exact unfinished queries durable, one bounded retry for transient403/408/selected5xx/transport,429Retry-After preserved across original-plan reruns; cache the complete validated country-scoped area list rather than silently shrink to9static regions. Original4queries/area remain. Per-country attempted/valid/failed/deferred counters and retainedfailedquery IDs are reported. (3) An ADDITIONAL hourly Reverb make=Zeta sweep at minute15, max2pages,55minute durableguard,96native-search-attempt-reservations/day; same primary/outbox/dedup/reminders,queue scope disables paid recovery. No source-wide retry for this job, so4reserved request attempts match2pages×2. It does not update scheduled-cycle readiness, originalscraperstats or coreclocks. AuthenticatedPOST/search/reverb invokes this exact guarded job; noforce option. (4) Private status separates lastscheduledcore and receiptcreation→Telegramacceptance latency from ownerbutton/FAKEactions,technicalclosures and physicalphonesound. Existing queueage/resource reporting remains. (5) NewFacebookregionalindex uses separateSerper credits/clock/cursor:2queries percore, weightedUS4/CA4/GB1/FR1/DE1/ES1, all model aliases in the broad query without mandatoryviolin/date; an auxiliary2/day lane protects ALLoriginal104/day plus new4/day core capacity. Total2500ONE-TIME allowance is unchanged. All originalSerper48Googlebackup+4FR/CAqueries and every otherprovider plan stay byte-identical.

OptionaldirectregionalApify uses the EXISTING discoverytask with2extraURLs×2results and.027run cap/1.7USDphase ceiling INSIDE unchanged5USDaggregate, ONLYverifiedsurplus after the entire originalschedule. It never replaces the old2USURLs or2detailslots. Regionaljobs/cursors are separate; resuming one never skips originaldiscovery. ExtraHTTPwait bounded25s; uncertaincreation retainscap/runID and cannot abort originaloutputs. Exactexpired404/410 closesjob withlostoutput state/cap retained; auth/transport/5xxremainpending. Output normalization and SOLDpriority unchanged. This code path is NOTlivecoverage until actualregionalruns and bounddatasets are observed. A purchasedcredit is not automatically recognised by the currentincluded-credit guard; do not promise a top-up alone enables it.

Pre-release evidence:40suites passed;16new integration regressions and independentreview pass. SameexactLewiston query(area654,msa) now200valid/2raw in Railway; its earlier403wastransient. Gov1726/29652still204empty while410/30583returnsbounddetail, sameclient/headers. OfficialDDGLitePOST also202/challenge/0links; no fallbackactivated, CAPTCHA/profile/proxyloops absent. LatestcachedApifyextraheadroomprotected(-1.376036USD), freeincludedremaining3.9764USD and36futureoriginalcaps3.06USD; these are conservativeledger/account-cycle measures, not a proved need to buy credits. NativeLeboncoin,keywords,Brave,Google,oldSerper/Tavily/Exa,privateUSreader files byte-identical. Noquota/cursorreset,purchases,newservice,newkeys,TESTmessages or rejectedfresh=1. Publish/deploy and actualruntimechecks still pending at this documentation point; do not declarecompleteGoal or100%recall.

## November16 — resumed goal; explicit France/Canada and invalid Apify credential

### Current acceptance and incident correction — November16,22EET

This section overrides older pending-rollout notes below.75999e3/CI43939814509/main778d4850 and reader603e0a6a were actually deployed.39suites passed. ShopGoodwill recovery and the fixed2collection US fallback passed isolated real controls and full auxiliary179 (148.136s/7747raw/0sent). Natural180 ran20:00:00–20:03:39UTC/219.207s/9680raw/4pre-deliverycandidates/3sent. Its actual fresh work included Google1ineligible403,Serper regional+backup,Brave16,Tavily,Exa and2officialApify runs; do not substitute queues/raw counts for engine coverage. All10Willhaben native403searches recovered through the privateUSreader; Gumtree and the unchanged nativeLeboncoin path remained functional. GD/AD204 and DDG202/challenge remain explicit access gaps. Exact provider counts/costs and the raw proof are in outputs/verification-20261116; before-fix production evidence also survives in /data/verification-20261116/natural22-before-fix.json. No quota/cursor reset, new subscription or alternativeActorpilot occurred.

Natural180 exposed TWO actual bugs, so it is NOT a zero-false-alert acceptance:
- An EMG MXRP-5 internal preamp for ZETA violins was sent as a violin. The compatibility phrase was treated as instrument identity; genericpreamp was deliberately not blacklisted but the accessory-role construction was missing. New narrow recognition checks preamp-for compatibility before instrument identity, preserving a complete instrument identified before the preamp, bundles in either order and an explicit whole-instrument sale in its primary description. English/French/German/Italian/Spanish/Dutch regressions and real violins with onboardpreamp are required. The exact erroneous receipt dba5bebadaf659919f4ec370 was corrected by editing its original message, technicalclosure recorded, timersNULL; its real prior ownerack was preserved. Never manufacture ownerfeedback/acknowledgement.
- The official Facebook detail run Dxygo6ebgkrpUoi4G returned2complete rows, but itemUrl linked to a group cross-post while facebookUrl held the actual Marketplace item. The old first-nonempty URL selection discarded both. New normalization chooses a valid individual Marketplace identity across observedfields, rejects conflicting individual IDs or a mismatched declarednumericID, credentials/nonstandardports and context-only group/search routes. Sold wins over isLive. The bound returned rows are oneSOLD1582071036091525 and oneactive440821049942771, not2activeviolins. The fixture removes the public contact number but keeps the relevant full instrument description. Existing expectedbatchID guard is unchanged.

Both source fixes are published and active: db1a010/CI43947550780 SUCCESS/main39da3832 SUCCESS20:16:04UTC. All39offline suites pass, including95search-quality and32Apify tests. Existing completed detail reimport recovered BOTHboundrows, no newActor/job, oneSOLDwithheld and oneactiveJV45previouslynotdelivered. The provider later revised the existing detail cost0→0.0124USD; it is authoritative settlement of the original run, not a new paid run. Normal guarded full181 completed20:20:22UTC/HTTP200 and delivered the recoveredJV45 plus a newlyverifiedUsedZetaStrados eBay880079092968. Originalpreamp alert remains technicallyclosed; no repeatSOLDalert. The natural180 proof is retained separately because it contained a real falsealert. After activation recover ONLY the already-paid, bound, completed2-target detail run through read/consume; no newActor, discovery/cursor reset or unboundID replay. Label this existing dataset recovery, not a fresh crawl. Preserve all costs/guards/receipts and route the recovered candidates through the normal primary/dedup/outbox pipeline. Require a normal guarded full cycle, integrity/ready/private401 and actual receipt-state checks. Remaining external access/pilot requirements keep the complete Goal unfulfilled; do not invent100%recall or silently restart the withdrawnLeboncoin experiment.



A final narrow notification fix is local pending publication: the real already-acknowledged eBay message returned Telegram400 with the exact description “message is not modified”; the requested buttons already matched. Treat ONLY editMessageReplyMarkup/HTTP400/error_code400 with that precise provider description as idempotent success. New alert sends, other edit methods,missing/uneditable messages and5xx remain failures.24notification tests including the observed response and negativecontrols, plus all39suites, pass. This changes no search/filter/Actor/budget behavior and requires actual post-deploy idempotent-edit/ready/private401 verification, not another redundant paid discovery cycle. Do not describe the earlier generic400logs as proven benign individually when their response body was not retained.

Current accepted source-code rollout: ShopGoodwill0ddcdf6/CI43936217924 SUCCESS/main42e71634 SUCCESS19:10:24UTC. All38suites/10recoverytests passed. Actual isolated container probe injected one timeout then made ONE anonymous real strados POST:200/empty-valid, attempts2/ok1/recovered1/healthblank/pending0, no notifier or production DB changes. This is not a full scheduled cycle or a demonstrated extra violin. Its complete natural22:00EET acceptance is still pending.

Shopify repair now local pending acceptance: the exact original collection JSON routes returned200 via the EXISTINGUS Bun service (EVS1product, StringWorks31), compared with native/HTML/Atom429. These are32products, not32Zetaviolins; the EVS Jordan with a vintageZetapickup is NOT a confirmedZetabrandviolin. Add a fixed2-enum /read-shopify protocol to the existing private service; no arbitrary URL/auth/cookies/public domain. Existing /read(v1/v2), /read-gumtree and sharedconcurrency2 remain covered by their original suites; /read-leboncoin stays404 and nativeLeboncoin code untouched. Main fallback checks exactURL/version/region/clock/2MiBbody and products list, retains all20original store requests (6terms/store+2collections), full descriptions/defaultcondition/stockfilters. Recovery removes only the exact failed native request from health; invalid rows preserve later valid records and remain partial. A separate durable allowance40/day/1240rolling, auxiliary32/day/992rolling, protects8core/day and never consumes Willhaben/Gumtree units. Same existing10/22schedule, no new Actor/search subscription or service. Require all39suites/11newShopifytests, CI, real function+app deployment/DTO/parser probes and the natural22:00 audit; raw200alone is not acceptance.

Historical implementation notes before0dd deployment (the current acceptance above supersedes the old local/pending status): Owner renewed the repair request after the incomplete-source report. Continue the authorized source repairs; working Leboncoin/Reverb/eBay/Gumtree plans stay intact. New ShopGoodwill correction is local pending publication: the recorded strados p1 transport failure had no per-request retry or durable rotated-query recovery. Keep the original8terms/description-search/body/3pages×40. The fixed anonymous read-only search POST gets one retry for transport/408/selected5xx only;429honorsRetry-After durably. Stage all original query jobs before HTTP and normalized cards in search:ShopGoodwill before completing each query, so cancellation preserves unfinished terms and collected URLs. At most2old due queries run AFTER the complete original plan; least-recent attempt prevents a permanently failing term starving other debt. No new scheduler/paid search/Actor or other-source cap change. Strict searchResults/items validation is based on actual public200empty controls; partial/invalid responses remain retryable, not healthyzero.10new offline regressions cover the recorded timeout, unrelated failure preservation, restart/rotation, cancellation/cards,429, schema, pagination and fairness. Require all38suites/CI/predeploy/deploy and actual runtime verification before calling this accepted.

Owner stop condition reiterated16Nov: finish the approved work and rigorous verification, then close the Goal and stop agent work. Do not create unsolicited extensions or permanent monitors. Railway scheduling/alerts continue independently. Preserve working Leboncoin exactly.

Latest verified deployment before the visibility correction: fd6692e, CI43905984919 SUCCESS, main dfeaa4dc SUCCESS16:20UTC. All37local suites passed. Its read-only Apify diagnostic is active; it changed no search plan/cap/reservation. Last complete functional cycle177 remains the307 acceptance below; latest natural22:00EET provider audit has not yet occurred. An encrypted copy of the existing15:30backup was restored successfully on the owner Mac:30tables/84865rows, source hash preserved, private key never uploaded. This is one off-volume recovery point, not an automatic cloud service.

Current narrow correction: the official already-loaded GovDeals953 asset module binds GetAsset(assetId,accountId,isPreviewAsset); normal public pages set false, while preview-asset URLs set true. Do not try true as access recovery. The same module treats STA+canDisplayAsset=false as unavailable. A controlled fixture reproduced the bot emitting that hidden object as an offer; no actual hidden violin incident is claimed. The correction holds only that explicit primary boolean/status, never missing/legacy flags, and keeps the candidate due for retry without SOLD/seen. A durable observation is bound to both IDs and GD1/AD2 separately; unreadable or sparse refreshes cannot erase it, a newer bound visible/future primary can. Response-start ordering prevents a late old positive erasing a newer hold. Native queues report detail_visibility_held separately from failed access. Empty204 alone stays UNKNOWN. No terms/pages/30detail slots/cursors/caps or other collector code change. Verification/publication for this correction must be recorded separately.

OWNER CORRECTION16Nov: Leboncoin was already working8/8in176; owner rejects further changes which may damage that working path. RETRACT ONLY ede1c87+20723a5 regionalLBCexperiment, restoring exact046bed5 leboncoin_native/gumtree_reader/readerfunction/CI+predeploy contracts. Keep eBay and the accepted Gumtree recovery. Remove leboncoin_reader and its experimentaltest; no reset/deletion of existing quotas,cursors,observations or receipts. The oneactualUSrefusalreservation and observedaccesshold may remain inert history, with NO runtimeLBCregionalcode reading them. Rollback requires CI/deploy/functioncode verification and one normal guarded cycle. After rollback do not resume LBCexperiments from the older goal checkpoint: preserve the working native8terms; a future correction needs a reproduced native defect and positive controlled evidence BEFORE activation.

Last full functional acceptance was307a374, CI43896256981/37suites, mainb8cb2a11 SUCCESS, functionfaf6c08b exact046. Full177 completed121.66577s/7448raw/1candidate/0sent: nativeLeboncoin8validfreshqueries/9HTTP200/3rawcards; Gumtree8validqueries/14HTTPattempts/3privateUSrecoveries/111rawcards, both errorfree. ALL5eBay175receipts are actually owneracknowledged and timersNULL; no physicalsound inferred. SQLiteok/outbox0/ready200/private200/unauth401, backup30tables84865rows restoredin isolation/samevolume. Originalquerycontract+scheduledGoogleBraveguards preserved. WithdrawnLBCmoduleabsent and /read-leboncoin404. Evidence: outputs/verification-20261116/leboncoin-native-restored-proof.json and restoration-checkpoint.

Current auction audit: actual GD1726/29652 primaryAPI204/0bytes, whereas GD410/30583 sameclient/key200 with boundidentity/fullbody. Saved1726 is DynaCPRBoard, not a demonstratedviolin, oldindexendNov13 and32Govclaims. Romania browser primaryheading confirms unavailable(soldORwithdrawn), valid410showsactualoffer. ServerHTTP200HTML is onlygenericHome/shell forboth, noH1/JSONLD. StandardRailwayanonymousChromium got403/AccessDenied for BOTHpages; do NOT activatebrowserfallback or retryprofiles. A bounded impossible-term APIquery returned0: searchText is applied; publicfrontend1.228MBbundle confirms the same/search/list and/assets/{id}/{account}/{flag} requestcontracts.204ALONE staysunknown/retry; do not declareSOLD or hidepartialhealth fromonecase.

A narrow diagnostic patch in aa9d752 (CI43901272225/deployment09ea579a SUCCESS) records each actualGovDeals/AllSurplus keyword/page attempt, includingfailures, and successfulresponse rowcounts. Nativequeries wrongly reported0 in cycle177 despite8/7HTTPrequests. Queryfactory, allterms/pages,30detailslots, clocks,cursors,APIbody,filters andclosurelogic were unchanged.13auctionregressions included originalpagination/failedpagepreservation. An isolated actual runtime query verified telemetry without production queue/cursor mutation. Latest fullfunctional acceptance remains177; natural22core verification is still pending.

### Current Apify capacity audit and diagnostic-only patch

The deployed resource diagnostic release is fd6692e (CI43905984919, maindfeaa4dc SUCCESS); the last accepted complete functional cycle remains177 on307. The fresh natural22:00EET core has not run yet. Preserve the native Leboncoin/eBay/Gumtree contracts.

Actual read-only Apify metadata16Nov16:11UTC: Free base0/included5USD, usage1.0236118016504852USD, cycle5Nov–4Dec, account ceiling15USD is NOT included credit. Current calendar ledger1.9398USD;38uncertain jobs retain2.11USD (October30/1.59, November8/.52). Exact37future scheduled caps3.145USD differ from the conservative auxiliary day-ceiling3.23USD. Together with held costs, auxiliary account headroom is negative1.363612USD; no Actor was launched or reservation changed.

DO NOT increase the existing details cap based solely on the public Listing+Add-on prices (.0062each on Free). Real individual-URL detail runs cwveGDP7YlXpkP8NU and MByUhA72NW55m5tSG both asked2targets/includeListingDetails=true and cost.0124, charged listing2/details0 under cap.02. The first had1no_items, the second2normalized records with descriptions and explicit flags. These samples contradict the assumption that every direct detail target necessarily costs two events; they do not guarantee all future costs or access. Keep discovery.065/details.02/monthly5 and all query plans/guards unchanged.

The verified resource_monitor patch adds only a read-only explanation to private status and owner-invoked /resurse: separate calendar/account schedule constraints, conservative unmetered protection and residual auxiliary room. It performs no HTTP/reservation/settlement, never treats protected caps as actual spend or a mandatory top-up, and adds no autonomous warning messages. Missing/stale/invalid account evidence is unverified. Regression fixtures use the actual mismatched account/calendar periods and retained historic uncertainty. All37suites/CI/deploy and current runtime proof passed, with an unchanged Apify ledger; this is not a paid Actor comparison or an access repair.

### Historical notes — superseded states and old pending actions

The sections below preserve earlier investigations. Use the current verified checkpoint and owner correction above, rather than reopening historical pending work. In particular, the former USLeboncoin experiment was retracted; it must NOT be resumed from an older paragraph.

eBay primary23a2b60 passed CI43884427086/35suites and deployedf08fdab5 SUCCESS14:21UTC. Isolated real-container main verifier: liveStrados accepted into ONLY the testoutbox, Jazzviola rejectednoise, 11003incident withheld/retry retained/notseen; no notifier calls. Normal auxiliary174finished140.37s/7488raw/1Kijijicandidate/0alerts:22newprimaryAPIreads,12liveSALEOBJECTS(not12violins),10holds. GenuineZeta237078164341 rechecked200: itemEndDate2026-10-18T20:54:41Z, OUT_OF_STOCK, available0/sold1/remaining0; correctly notsent. Originalquery/guardhashes unchanged; originaleBayfilehashbd136d08… unchanged in174. SQLite/readiness/auth/outbox/backuprestore passed; 38Apifyuncertainties/2.11USD remain. LBC public mobile route became HTTP403 on home AND one independent API control; the earlier8/8success is not permanent coverage. Do not weaken the source's explicit error or retry fingerprints/paidActor guards to hide this.

A separate controlled native eBay search proved an actual recall defect: SAMEUSstrados/category619/limit50/newest/filterquery, only RO contextualLocation header differs. WithRO:200/total0. WITHOUTshippingcontext:200/total3 usedZetaviolins, including840131807941/880079092968/156024034616; firstIDhad0priorreceipts. It is not an IP diagnosis or proof everyquerybehavesidentically. Preserve ALL16markets,10rotatingqueries,2pages×50, originalROheaders/shippingobservations, then add a SAMEPLAN global pass withoutshippingcontext. SharedREST-IDdedup preserves the originalROobservation; newglobal-onlyoffers have ships_to_ro=None, never fabricated Romanian shipping. Add query provenance for incomplete cards and percontext actualattempt/raw telemetry; malformedsearch/challenge is not healthyzero, badrowscannothide latervalidrows. Newwide-only guard10h has separatecore/aux keys; originalROplan alwaysruns. New independent reservation max640/daycore+640/dayaux,39680rolling of which19840reservedcore; failurescount, extraspauseon429/allowance. NativeROqueries/oldcaps/cursors/paidproviders are untouched. Official defaultBrowse5000/day is documented, not an observed accountbalance: planned nativeRO640+wide1280+details400=2320/day BEFORE unrelated/manualoriginalROcalls, not a guarantee for allaccountusage. No purchase or newkey.9globalregressions and all36localsuitespassed; CI/deploy/full wide-run/newalert verification still required.

eBay follow-up after the successfully activated044c6e2 nativeLBC zero-response repair:173finished120.70s/7401raw/2candidates/1alert, all8LBCresponses validated/noLBCerror/no duplicateLBCalert. The alert was an OLD Brave-queue eBay286693351748 candidate markedUNKNOWN, not a fresh Brave result. Actual BrowseGET404/API_BROWSE11003 saysIDnotfound, not provenSOLD; receipt9fc945325ca6754e16c21c68 was technically closed and its ORIGINALphoto caption corrected, ackNULL/reminderNULL/pushNULL/attempt0. Do not reopen that old receipt or invent reading. Final backupzeta-20261116T140200969815Z.db.gz:30tables/83713rows/11258657bytes, isolatedrestorevalid/samevolume. Full goal remains active.

Current eBay repair adds fixed-host get_item_by_legacy_id before index/HTML delivery. Actual controls in Railway: nativeUSsearch200 found840131807941 (usedStradosviolin), USdetails200/USD1500/IN_STOCK/futureend and GBdetails200/GBP1135.16convertedfromUSD1500, sameID/body.237180927896 is a primaryIN_STOCK JazzVIOLA even though platformcategoryViolins: sharedclassifier still rejects it. The incident286693351748 again404/11003. No secret/export/sellercontact/TEST was used. New API parser binds legacyID, RESTID, officialURL, exactvariation; full description/brand/model/category/condition/localcurrency replace index evidence. Localeaspect labels are normalized consistently acrossLatin/Japanese/Korean. Missing/contradictory stock or endtime remainsunknown; currentboundIN_STOCK can prove live, pastend/allOUT_OF_STOCK holds for retry.11003/11004 are regional temporaryholds, NEVERsold/seen; group/variant errors/auth/transport/quota/HTML404 do not fabricate a hold. Differentvariation/foreign redirects cannot borrow availability. Boundterminalstock is shared byID+variation; a newprimaryLIVE clears it; unknown/lateoldobservations cannot. Market-specific cache avoids mixinglocalcurrency or a regionalnotfound with anothermarket. OriginalHTML/unknown route remains on failure; currentboundHTMLlive may recover a staleAPIhold. Stripedperloop locks share concurrent checks; cache120slive/unknown,300shold; negativesdurableuntilcurrentpositive. New independent freeprimary ceiling400/day/12400rolling; auxiliary300/day/9300rolling protects100core/day, without changing any native search/cursor/paidcap.22focusedregressions plus prior35-suite run; final CI/deploy/runtime verification is still required for this patch.

Native release536153f passed CI43878886472/deployfe494169 and auxiliary172:130.13s/7478raw/2candidates/1acceptedTelegram. Exact3269447854 was discovered by broadzeta (not manual injection), same-ID primaryactive verified, then Telegramaccepted13:48:50UTC and ownerack13:49:01UTC; remindersstopped/noPushoverPOSTbefore10min. The other Kijijicandidate was NOT delivered. Contract/scheduledGoogleBrave guard hashes unchanged; SQLiteok/outbox0/30tablebackuprestore valid. Full cycle exposed a real schema mismatch for the other seven LBC terms: native zero responses OMITads but provide total,total_all,total_private,total_pro,total_active,total_inactive all integer0. Accept only that explicit counter contract; malformed/inconsistent/challenge responses remain failures. All8searches were attempted; earlier diagnostic sayingunattempted was inaccurate and is replaced with unverifiedresponses. The zero-response repair requires its own CI/deploy/full-cycle acceptance; do not hide172's partial-source evidence.

Free native Leboncoin breakthrough after the ordinary HTTP403: actual Railway anonymous mobile protocol (MIT etienne-hd/lbc1.1.9 reviewed; pinned curl_cffi0.17.0 AsyncSession) returned HOME200/search200/individual200/HTML200. Broadzeta/category30/wholeFrance/full-body search genuinely found3269447854 among3cards; same-ID individual statusactive/body/price3500EUR verified. It was NOT a supplied-URL seed or paid Actor pilot. Add LeboncoinNativeScraper with the same8French rotation, newest35 plus one durable rotating older page when needed, no age/year/title-only/location filter, no login/proxy/key. All original web/Actor plans stay; Actor remains disabled/protected. Search cards never prove live: the existing durable primary verifier reads the fixed per-ID API, validatesURL/ID/category/offer/body, preserves negative/held evidence and full primary identity for unknown stock. Stale negatives may be cleared ONLY by a newer same-ID active primary record; access403 never means sold. Physical condition/state is not availability.15native regressions plus all34offline suites passed; CI/deploy/actual normal cycle acceptance must be recorded separately. No claim of permanent access or complete inventory.

US egress control for Gumtree now returnedHTTP200/21ads with realindividual /p/ links through the EXISTING us-east4-eqdc4a service/Bun. They are Zeta homonyms (pushchairs/tools), not21violins. The SG native/Node/Chromium247 remains unresolved in the active adapter until the regional reader/parser/primary route is implemented and verified; one controlGET is not a healthy-source claim. No new service, region/cap migration, proxy purchase or quota reset occurred.

Continuation found and reproduced a separate account-headroom defect: `apify_costs.checked` advanced on EVERY metadata reread, so `reconcile` could count an unchanged cost again after the account snapshot. Keep the4-column cost table/history/caps, but record first/increased monetary observations in a separate `apify_cost_changes` table under BEGIN IMMEDIATE. Account guard uses that clock, falling back conservatively to legacy checked timestamps. Unknown/expired/no-run-ID jobs retain their ENTIRE caps, including all30October+8November holds; no pilot is unblocked merely by this patch. Regression failed on old code with.20headroom/.17scheduled/.02request, then passed.26Apify tests include legacy migration, unchanged/decreased/increased costs, concurrent reads and foreign-run rejection. Validate full suites/CI/actual deployment and guarded cycle separately.

Two additional free LBC routes were researched from primary MIT`etienne-hd/lbc` and Unlicense`RSS-Bridge/rss-bridge`. Actual SG POSTapi.leboncoin.fr/finder/search with broadzeta/category30/body search returned403; officialRSS-Bridge bridge01 returned500/HTML, no useful feed. No package, cookies, proxy, Actor or collector was added. Ordinary free native search is distinct from protected paid Actor work and did not bypass that guard. Official Apify help confirms retention expiry; Free cannot buy extra credits without a paid plan. Current public Starter pricing19USD/month differs from older help29; no upgrade/purchase was made, and taxes/actual checkout are not verified.

297c541 passed CI43866267789 and actual Railway activation. Owner saved SERPER_API_KEY and rotated APIFY_TOKEN; approved variable deployment6a5d5f0f passed all33 suites plus both authenticated task checks. Usage/profile/limits now200; current sampled account1.023549USDused/5included, cycle5Nov–4Dec. Auxiliary169 ran141.05s/7289raw:8new Serper queries (4FR/CA+4unchangedGooglebackup),15raw/14distinctcandidates/7durablydeferred;13newKijijiqueries. No new Google/Brave/Tavily/Exa/Actor runs. Exact3269447854 still undiscovered. One Reverb price-drop receipt was accepted by Telegram; cycle total_sent0 exposed a missing price-drop counter, repaired with success/failure/restart regressions. Kijiji's1new candidate is NOT proof of delivery. API104223395 actually reportslive/1.73USD/173cents; preserve that evidence, do not invent a parser error or safe purchase.

GovDeals/AllSurplus changed frontend configuration: strict inline __APP_CONFIG__ now has the public maestro config, main.js only empty defaults. Add inline JSON parsing with fixed HTTPSAPI host validation, retaining legacyJS fallback. Actual isolated Railway probe restored GD/site1 and AD/site2 search31rows and matching primary detail controls; those include sandals, NOT31violins. Full suites pass locally; activation/final cycle evidence is separate. Serper diagnostics distinguish the8/day auxiliary lane from exhausted lifetime credit, and retain per-query actual status/row counts without changing quotas/cursors/queries.

Protected nativeLBC pilot was refused BEFORE any job/Actor, so it remains disabled. Read-only audit found30old real October run IDs without cost settlement (caps1.59USD), all nowHTTP404;8NovemberPOST-uncertain reservations have no run ID (caps.52USD). Do not label these fixtures, invent zero cost, reset guards or bypass the account protection. Current account balance alone omits these conservative holds. Any further repair must preserve financial uncertainty and the scheduled Facebook reserve; no nativeLBC access/recall proof exists yet.

Owner resumed the existing goal explicitly. Preserve all original sources, aliases, languages, regions, quotas and10/22 schedule. Audit Leboncoin3269447854: primary Chrome page is a used Zeta5-string offer, EUR3500, published14September; exact filter accepts it, but current queues/history/receipts have no ID. Legacy native Leboncoin is disabled; web matrix alone (including a Japanese-term FR query on15Nov22:00) is insufficient. Google JSON returns403 API_PROJECT_NOT_ELIGIBLE, not exhausted credits. No working primary access has been recovered merely from HTTP200: BingRSS returned unrelated Zeta companies/apps and was rejected; DDG202, nativeLBC HTTP/Node/Chromium403, Zikinf403, publicCSE no valid item results.

New optional Serper source adds4explicitFR/CA queries and replays the UNCHANGED48-query Google plan on its own cursor only when the latest attempted Google observation proves ineligibility/missing credentials. All old plans/cursors/caps remain. SERPER_API_KEY is owner-entered in Railway. Signup2500 is ONE-OFF: lifetime reservations include failed/uncertain POSTs, daily/core/aux protection, no automatic topup or credit reset. Responses require exact query echo and organic schema; old active offers remain eligible. Snapshot/warnings expose Serper separately. Kijiji retains every French query and adds deduplicated English variants, with actual query telemetry.

Actual authenticated GETs from the running container on16Nov returned401 user-or-token-not-found for Apify usage/profile/limits. Token has expected prefix and no edge whitespace/literal quotes; its value was never exported. Old account usage0.9614USD was stale/error-marked, not a current balance. Owner was asked to replace APIFY_TOKEN directly in Railway. Auth guard retains only a fingerprint, prevents further Actor reservations/POSTs after proven401, preserves verified cached FB delivery, and lets a replaced credential retry without resetting any guard/budget. A scoped account403 is not treated as invalid Actor access.

Optional pinned Leboncoin Actor q5xh9KX4Wbn9i9cPA (automation_craft/leboncoin-scraper) has reviewed schema and includedFR residential routing; no Telegram secrets/monitor/title-only/age window are passed. Full8French native queries are kept; pilot uses one broadZeta search, never the supplied item URL as fake discovery. Default disabled until protected live pilot. Existing shared Apify5USD/account/aux reservations protect Facebook, plus2USD local phase cap; per-run cap.03USD. Persist input and run ID; uncertain POST is not relaunched, only its phase consumes its dataset, actual coverage rows distinguish requested from observed/complete. Primary detail status needs same URL/ID, active+detailsIncluded; freshlive6h, negative persists until current positive; reserved remains withheld/unknown and failed/absent-in-search is not sold. No live native/Serper benefit is claimed before activation/evidence. Required suites now33, including14regional,9auth and15nativeLeboncoin contracts. Goal remains active with live credential/access validation outstanding.

## November2 — bounded platform research and owner FAKE feedback

The original broad goal remains paused. New standalone owner request: first evaluate REA and alternative monitoring platforms, then add a manual FAKE button to alerts. Research is saved locally in outputs/research-20261102/platform-comparison.md and rea-proof.json. REA6.8.0/Node24.22.1 analyzed four public Crawlbench UI modules as inert text; no backend, authenticated results, paid trial or superior Zeta recall is claimed. No proprietary platform code was incorporated. Public Outpost rules omit some old/quiet-hour offers; do not import these or profit/AI rejection thresholds. Crawlbench price-lookup's ASCII helper is not suitable for multilingual violin matching. Existing search sources/terms/regions/caps/10–22 schedule are unchanged.

Owner FAKE feedback is exact-offer and reversible. Preserve receipt URL/text and append history; suppress that offer's delivery/drop/digest/reminder through the existing shared review guards, never a model, price band, merchant or all Zeta offers. Reverb/eBay canonical IDs and exact Facebook item IDs bind locale/tracking aliases; foreign hosts/IDs do not match. FAKE clears all reminder timers for the same offer but acknowledges ONLY the clicked receipt. Undo restores any prior correction, preserves history/acknowledgements and never restarts old alarms. Existing source quarantine still applies after undo. Keep FAKE available after Am văzut and show its manual origin; do not claim automated authentication or ML training. Current labels provide future review examples, not a global classifier. Required dedicated suite tests retention, restart, identity, undo, auth, outbox fairness and no broad suppression; total30required suites. Validate CI/predeploy/actual deployment; no extra paid search or TEST is needed for this button change.

## October27 — approved persistent goal, protected discovery and deferred details

- Final owner steering (28 October, Bucharest): freeze new extensions; finish the already-authorized repairs and verification, then close the goal only when its acceptance conditions are actually met and stop agent work. Do not stop the Railway scheduler or alerts. External blocked requirements must remain explicit, never renamed complete.
- Reverb `200ec2f` is activated (CI40601006319; deployment2cbe8c13 SUCCESS23:18UTC). Guarded cycle23:19:44–23:21:31UTC completed in106.7s:6817raw,2new/2Telegram-accepted;19fresh native Reverb API requests,83raw/51unique candidates. Both alerts had primary API LIVE evidence; Strados remains low-interest. These were new to delivery history, not necessarily newly published that day. All10Reverb queries plus makeZeta remain; no new paid engine/Actor calls, scheduled guards unchanged. Willhaben10fresh native queries/42raw recovered. SQLite/outbox/auth/readiness/isolated restore passed; backup is on the same volume.
- Bounded Gumtree diagnosis from the actual Railway process returned HTTP247 for zeta and the three failing queries, with no redirects. A Node200 invalid layout now counts the received HTTP response while preserving content failure; Node247 is reported as that status, without inventing a missing response. Queries, parser, browser/Exa fallbacks and quotas are unchanged. This diagnostic correction does not claim the platform's access block is repaired.
- Auction controls: the same configured anonymous API returned200 with matching asset10292/account4740 on GD/site1 and AD/site2; asset2530/account9098 returned204/empty on both, while public HTML was only a shell without H1. Zeta search returned28rows per control, including GD rows in AD search. Do not swap IDs/business routes or infer SOLD from204. Per-lot detail remains unknown/retry; successful controls do not prove the missing lots are recoverable.

- Actual07c49a4 runtime precision probe:103084523/102519209 dead via API sold;93290892 Strados live/eligible/low-interest;97247657 MIDIcontroller,97247192 FXprocessor and92385165 viola are live sale objects but classifier noise. No alert/TEST was sent by the probe. Detail API CLOSED now writes the same bound global hold used by native discovery; blocked rediscovery in another locale/provider cannot reactivate it, and current primary LIVE clears it. Thirteen API regressions include the public verifier workflow. CI40600257559 passed after isolating the flaky30ms Willhaben test from SQLite/thread startup; runtime deadlines unchanged. Final updated release activation/full cycle remains separately required.

- Reverb repair is supported by actual SG requests with the SAME existing configured token: legacy X-Auth-Token403, legacy+HALContent-Type403, documented Bearer+HAL200 with valid listing collection; anonymous403. No credential was exported/rotated and no new service was purchased. Common fixed-host headers now serve discovery and detail checks; API redirects cannot forward Bearer. Preserve all10keywords+makeZeta,2pages×50, full descriptions and no RO shipping filter. Primary API confirms103084523 and102519209 SOLD. Same make query returned15raw/default,5RO,12US; all15makeZeta/live includes accessories/bass/new stock, not15wanted violins. CI/deploy/full-cycle activation must be verified separately.
- Reverb schema/identity/state are independent: malformed collections are partial, bad rows do not hide later rows, missing state stays durable unknown, status-only LIVE cannot borrow index identity. Primary title/description or brand/model/category is read independently; blocked HTML retains weak identity. Contradictory/invalid web links and redirect IDs cannot prove live/SOLD. Original HTML fallback remains after incomplete API. Native and detail-API closed states persist by numeric ID before dedup; a current bound LIVE can reopen an unalerted legacy-seen item without deleting history or resending a delivered URL. New required API/discovery/workflow suites bring total to29;13API/8discovery/6workflow contracts plus existing suites.
- Predeploy children receive separate temporary DB_PATH files regardless of Railway's live environment; a regression attempts SQLite writes in every mocked child and proves the injected live file and parent environment unchanged. Apify --check remains read-only configuration/task checking, never an Actor launch. Actual backup/isolated restore after the Willhaben run:27tables/28116rows, same volume, not offsite.

- Owner requests stronger emphasis on Reverb after finishing the current Willhaben/quarantine verification: two personally relevant violins were found there. Prioritize reliable primary access/status, fresh discovery and alert latency without reducing any other source/term/region. Reader rollout uses an explicit v2 request header; missing header receives the exact legacy v1 DTO, other versions fail before upstream. Deploy compatible worker before main v2, verify actual runtime, then one guarded full cycle. No scheduled guard/cursor resets or paid alternative pilots.

- Actual US item probe1363838209 returned HTTP308 with primary Location/body pointing to the Willhaben category and sole fromExpiredAdId=1363838209. It is explicit expiry, not evidence of a live EUR1900 violin. Reader v2 preserves the REAL status and Location; original-ID-bound expiry is withheld before independent extraction. Same-item/query redirects may follow up to3hops, each with its own durable reservation under the same total deadline. Other ID/host/query/loop is withheld, never borrowed as live or sold. Tracking cannot erase the original ID; only the fixed item reader request strips tracking.24client/integration+9worker tests cover these cases; CI/deploy/live verification is still required for v2.

- Configured-reader predeploy caught two offline fixture assumptions before activation: legacy parser tests now explicitly mock the optional route, and CI exercises a configured mock reader for all26suites. Independent full recovery after direct+private failures accounts for every failed request, avoiding a phantom timeout; original direct parse diagnostics survive failed recovery. Added regression brings reader suite to17. The failed configuration deployment left the last healthy main running; activation must be reverified on the corrected release.

- Willhaben optional private US reader supplements the direct GET before the unchanged Exa/cache fallback. All10native query slots and exact keywords/categories remain. Fixed host, one anonymous GET, no redirects/cookies/public domain;4KiB input/2MiB body/12s upstream deadline/concurrency2. Durable main ledger200/day6200/31days, auxiliary160/day4960/31days:40/day reserved for core SEARCH, every primary detail uses auxiliary. Reader HTTP200 is accepted only with current version/region/time, same query/item and valid Next searchTitle echo. Original item ID survives tracking and is checked before redirects/status parsing, including404/410; same-ID slug aliases remain valid.24client/integration and9worker contracts pass offline;26required suites. US probes returned valid native data for10queries, no confirmed new violin. Production activation/full-cycle evidence is separate.
- Quarantine ca6de43 passed CI40595270742 and runtime on Railway: actual SHA matched, ready/private200, unauth401, SQLitequick_checkok. Exact owner-approved Classy host is active;10retained receipts all had actual owner acknowledgements when read, Telegram/push timers0. Eleven offline tests cover retention/fairness/restart, stale verification after release, hold racing push and photo-to-text fallback. No other merchant was automatically quarantined. Measured Apify account:4.257288USDused/5included;16remaining scheduled caps total1.36USD versus.7427includedleft (maximum planning shortfall.6173, not future charges).
- Owner explicitly approved ClassyMusicBoutique quarantine until merchant review: searches/history remain, no new/drop/digest alerts or reminders. Ten existing receipts had timers cleared and were technically suspended without changing real acknowledgements; other domains were not quarantined. Durable exact-host policy now guards Telegram/Pushover, active push cancellation, pending queues and restart. Held candidates/outbox rows are retained and excluded BEFORE claim/LIMIT, preserving other sources' capacity; release permits fresh verification, not automatic revival of old alarms. Nine offline contracts include35+35held rows ahead of other deliveries and a hold racing a Pushover POST. All24required suites must pass; activation is recorded separately. No default domain blacklist is embedded in code; the owner rule is private persisted state.
- Follow-up live cycle102 on fe128fb completed99.6s/6577raw/5sent:3new DDG candidates plus2previously queued ClassyMusic products, all availability UNKNOWN. DDG attempted3fresh queries,2pages parsed20raw, thirdHTTP202 stopped without losing its cursor; other paid engines/Actors made0fresh calls behind unchanged guards. Gumtree fetched46cards but3queries stayed247: partial recovery. Outbox0/quick_checkok/private200/unauth401. Live audit found OfferUpUUID3b32aed8-b98b-3c09-a73b-2f220d215b75 markedSOLD in a primary-page index (crawled last month). The alert was edited/technically closed, owner acknowledgement preserved and push_attempts0. Negative evidence was pinned by UUID, not domain blacklist. OfferUp status now precedes structuredInStock, excludes seller description/Soldby/recommendations, validates the same UUID/numericID and extends the durable index guard/shared card extractor.93quality/13DDG tests and all23suites pass offline; this follow-up needs its own CI/deploy/runtime verification. NodeSG403GeolocationUnavailable and BunUS403 did not recover that primary page. Temporary private US probes verified SG→US connectivity and Willhaben200, with no production-volume migration, credentials or public domain; the probe function is being returned to a completed script after testing.
- Source recovery continuation: added an independent, anonymous DuckDuckGo HTML first-page collector using the shared full term/domain planner, default8 queries and a durable10h guard. It supplements all existing collectors without touching their limits/cursors. Every query echo must match; challenges/ambiguous empties are errors; malformed/private/Yahoo links are rejected per card. Reverb negative snippets are URL/ID-bound, combined across duplicate cards and persisted across provider queues; a current primary live check supersedes saved index evidence. Exact final parser executed against Railway's real saved HTML:10raw/10parsed, including eBay257522958568. This is index discovery, not10active violins or measured incremental recall.
- GovDeals/AllSurplus current primary deadlines supersede stale cached search deadlines; duplicate-row contradictions require primary confirmation. Returned IDs must match the requested lot when present.204/empty/mismatched data remains unknown, never ended proof. All historical auction queries/pages/detail caps remain. Willhaben/Gumtree can reuse only parser-validated exact-query Exa observations for10h after a fresh failure or protected auxiliary reservation; cache retains original age and partial-health label, never fresh coverage.
- A bounded Node GET transport reuses Playwright's installed runtime for Gumtree before Chromium/Exa, with exact public host/path, same query/item across redirects,2MiB body cap, concurrency2 and total deadline including capacity wait. No cookies/proxy/new dependency. Railway SG probe: Python247 versus Node200/21parsedcards for q=zeta; those cards include nonviolins and are not21violin discoveries. Primary Gumtree247/403 gets the same free fallback before the existing paid reserve. This patch adds required auction/DDG/Node suites (23total); CI/deployment/full-cycle activation proof must be recorded separately.
- Natural scheduled cycles99/100 were audited to completion:08:00UTC (10RO),242.70s/8493raw/2sent;20:00UTC (22RO),153.27s/6928raw/1sent. A separate Marktplaats price-drop alert (EUR2200→1800) is not included in cycle100's new-listing count1. Each core attempted16Tavily and6Exa queries plus1Google403(not eligible); each launched one Facebook discovery and one detail Actor. Morning Actor datasets were partial; evening runs succeeded. These counts are attempts/raw data, not confirmed active violins. Both Brave cores made0HTTP requests because migration incorrectly treated modern cached-queue stats as32daily calls. Actual ledger704/1000month, no core daily row,16aux calls. Migration now uses recorded query attempts/auxiliary lane; unknown legacy rows still conservatively count32, existing ledgers/monthly cap remain unchanged. No quota reset or additional search was used for the audit.
- Incident: cycle100 delivered Reverb82035982 asUNKNOWN after403, even though its saved Exa markdown had a title-boundSOLD header and“This gear has sold”. Reverb primary status is now checked before structured/live returns, excluding seller prose and related/recommended/similar/suggested/promoted sections. Extracted title-bound closed evidence plus inaccessible current primary creates an availability_conflict: noalert/new/drop/retry delivery, candidate retained for recheck without seen/dead marking. A current primary live check supersedes stale index evidence. Generic sold-as-is, included-case descriptions, old publication dates and other hosts are not closed evidence. All20offline suites pass,78search-quality tests; independent targeted review passed. Deployment/runtime proof is recorded separately in outputs/verification-20261027; do not infer activation from this note alone. Query/region/alias/cadence/caps are preserved.
- Offline Actor comparison now separates strict comparability from paired observations. Valid Official/Curious/Black/Memo plans differ in bound type/value or availability, so strict equivalence is still refused. When every non-scope guard passes, the report exposes unique overlap and both observed differences with declared scope differences and no superiority/recall/stock claim. Invalid contracts, queries, times, failed/partial runs, missing cost, error rows and result-cap truncation still withhold the paired observation. Eleven offline regressions include real cross-Actor plan contracts, duplicate handling and redaction. No provider, database, notification, runtime collector or budget change. Live alternatives remain untested behind the unchanged account reserve.
- Guarded cycle 98 on d87339c completed in 115.6s: 8,141 raw results, 8 alerts sent, 21 reported modules and 6 partial sources. The eight alerts are previously queued ClassyMusic violin-title candidates, labelled UNKNOWN availability; active used stock is unproven. Their delivery receipts were accepted, acknowledgements remain NULL, and Telegram reminders/Pushover are scheduled. No new engine query or Actor ran; scheduled guards stayed unchanged. SQLite quick_check is ok, outbox is empty, readiness returns 200 and unauthenticated private endpoints return 401. Runtime remains used-only, at 10:00/22:00 Europe/Bucharest.
- A single removed Craigslist posting (HTTP 410) caused a misleading source warning. Only official individual-posting 404/410 now count as answered terminal items and detail_dead; they remain withheld and retain their existing retry. Search/API/reference 404/410, foreign/lookalike hosts and 403/429/500 remain access errors. Nineteen Craigslist regressions cover redirects and preservation of a prior search failure. Queries, caps, queues and delivery policy are unchanged. This diagnostic patch requires its own CI/deploy verification; the natural 10:00 fresh audit remains pending.
- Follow-up backlog audit found web-index preferred titles still at legacy priority2: only incomplete/native cards were being ranked. All new web candidates now receive the existing detail_priority; due saved web/native priorities1/2 are re-ranked in the same claim transaction, without rediscovery. Delivered priority3 and future leases stay unchanged; the25%oldest share, candidates, query slots and caps remain. Two regressions failed before/pass after (13native_recall total). Local isolated5040-row/2KB-body benchmark:claim20 in3.384s,15preferred+5oldest,5040rows retained; not a Railway SLA or proof of new live violins.
- Primary JSON-LD/microdata itemCondition now recognizes only the four canonical schema.org condition enums. A matched primary Product is required by actual URL or H1; synthetic microdata URLs cannot prove identity. Conditions aggregate across matching representations, explicit Offer condition wins Product defaults (Offer links may be checkout URLs), explicit unknown does not inherit New, and conflicting/partially known evidence stays unknown and eligible for manual verification. NewCondition becomes Brand New for the existing used-only filter; Used/LikeNew/refurbished/damaged do not become new stock. Unrelated/aside metadata, malformed enums/types/offers and 'new strings' cannot falsely classify a used violin as new.68search-quality tests cover reviewer-found counterexamples and primary-body fallback. Unexpanded nested AggregateOffer stays uncertain; one closed variant or representation cannot hide another available offer. The same actual URL-or-H1 binding now protects identity and availability from unbound singleton recommendations, while URL-bound products with generic headings remain eligible. No dealer blacklist, new query, dependency or paid extraction was added; the existing used-only policy receives the primary condition evidence. A read-only ClassyMusic JLP probe returned500/unknown, not proof of availability/condition or a recovered missed violin.
- Queue diagnostics retain all existing counters and add due_never_claimed plus oldest_due_never_claimed_hours. This separates saved history/future retries from currently due records with no prior claim in that namespace; None means no such record. A claim is not completed primary verification, and an item may have been delivered through another source, so these are not counts of missed/unread violins. One read-only aggregate replaces two queries; no candidate, lease, attempt, ranking, paid budget or cadence changes. The55th search-quality regression checks100h previously claimed history versus12h future and4h due unclaimed rows, including no queue mutation.
- Multilingual follow-up reproduced two missed identities: native Korean 제타 전자바이올린 and typographic JV‑5/JV–45. NFKC now also normalizes six common dash forms for matching; Korean 제타 joins the existing native-brand vocabulary. Title/full primary-description/metadata identity remains independent of preference. Narrow Korean case/accessory/buy-intent/explicit sold guards distinguish whole violins, included/not-included cases, only-accessory sales and ambiguous string-count-only leads; used condition described as almost new stays eligible. Native Korean/Japanese Strados names retain low interest without exclusion. Korean search phrases append to the same existing additional OR group; no original clause, query slot, source, cursor, cadence or cap changes.26identity regressions include primary-description replacement, Unicode codes/preferences, included accessories, explicit negatives and reviewer-found counterexamples. These are text/metadata improvements, not a visual classifier or a proven new Korean-platform collector.
- Public Facebook group1451215205160098/ElectricStringPlayers was readable without login in the local browser, but Railway plainHTTP and anonymousChromium both returned200/titleFacebook with no public-group text or individual post links. A January2026 community recommendation mentions old Zeta sales there but is not dated primary-sale evidence. Group collector remains inactive; neither200 nor an accessible local browser proves server coverage. No account/cookie/Actor/proxy was used for this probe.
- Verification diagnostics now separate actual rejected reasons, deferred work, retained unknown-availability observations and expanded collection leads. Unknown remains eligible under the same primary-identity/delivery rules; its counter is not evidence of a dropped alert. Reason counters can overlap (identity/deadline deferrals); do not sum them as unique inventory. Live6083e5e cycle96 completed147.43s/8144raw/0new/0sent, with all scheduled guards unchanged and zero fresh engine queries/Actors. Facebook returned2cached verified details and3strong unknown cards; all3URLs were already delivered, primaryHTTP400 remained explicit, and no duplicate alert was generated. Readiness200, SQLitequick_checkok, outbox/openalerts0. All20offline suites pass with the reporting change; natural10RO fresh-provider verification remains pending.
- Final cache audit found a strong Facebook violin title with no checked details that could never reach the existing unknown-availability route. Strong saved candidates now enter the same primary verifier/queue as search leads, without fabricating live flags or verification; weak cards remain durable and no Actor/budget/cursor is added. Complete primary results and known sold/pending/hidden/not-live evidence override discovery identity. Negative discovery evidence is persisted for existing URLs; missing flags cannot clear a known hold, cached negative evidence is checked before positive TTL, and every cached detail ID must match. Temporary holds can re-enter the original two detail slots after the unchanged72hTTL without rediscovery; explicit positive detail clears their flags. Logs separate cached verified details from strong unverified candidates.17focused regressions and all20CI/predeploy suites cover primary403/404, negative/partial/wrong-ID cache, reactivation, dedup and outbox without alerts/Actors in tests.
- Canonical Apify MCP schemas revealed a missed Curious Coder field: top-level redacted_description. Normalization now preserves it, snake-case photos/location, explicit primary descriptions and safe numeric prices across all observed schemas; malformed text/NaN/bool/negative prices cannot become evidence. The original collector/tasks remain unchanged. Operator apify_preview --search is now explicitly auxiliary and cannot borrow the scheduled discovery/account reserve; it was NOT run live to circumvent the rejected fresh probe. New offline apify_compare prepares one-URL Official/Curious/Black/Memo plans and compares saved outputs without API/DB/notifier calls. It requires actual costs, known actor/scope/bounds/time/completeness, rejects partial/invalid/cap-reached comparisons, strips seller/contact data and never calls actor-output eligibility confirmed inventory. Input contracts are versioned test fixtures; outputs/ is not a test dependency. That release required19suites; the subsequent Facebook unknown regression brings the total to20.
- Gardiner conditional-cache experiment from Railway: browser HTTP200, no ETag or Last-Modified, Cache-Control no-store/no-cache. No conditional cache/feed adapter was activated without a useful contract. Existing calendar/catalog monitoring is retained. Source audits found no new verified RSS/sitemap; historical archive/PDF links are evidence, not new active offers.
- Live native-card run on30a4f0f completed approximately114s with HTTP200,0new/0sent and unchanged scheduled guards. It exposed a large Zeta-homonym detail backlog. Deferred verification now orders preferred JLP/Jazz/JV/burst clues before other violin clues and broad homonyms, retaining the queue's existing oldest-item share and all candidates. Due native payloads already saved by the previous version are re-ranked at claim without requiring rediscovery; leases, attempts and existing higher priorities remain unchanged. JV/JVS codes with spaces or hyphens also receive the existing preference label; no extra query or year/score exclusion. Regressions cover80homonyms versus a20-item batch, restart without rediscovery and an unexpired lease; nothing is deleted. Natural10:00 scheduled-provider validation remains pending.
- Native-card recall audit found that sparse `Zeta`/`JV-4` cards and generic violin cards returned by Zeta-scoped queries could disappear before reading the item. Query provenance now survives in Marktplaats/2dehands, Kijiji, OLX, Subito, Schibsted, HiBid, ShopGoodwill, MercariJP, Willhaben/Gumtree (including extracted-link fallback) and Shopify suggestions. Weak cards enter durable primary verification; 403/timeout retains them without alert/seen. Query-only hints force this path even if later card metadata appears conclusive. Shopify collection tags are weak item metadata, never an invented query; duplicate suggestions retain full collection descriptions. No search term, source, region, cadence or provider cap was reduced or enlarged. Extra candidates can use existing detail slots and queues; this is conditional recall demonstrated offline, not measured new live inventory or unlimited free detail capacity.
- A pickup-object title alone is not a violin. Primary `Zeta pickup`/`Zeta violin pickup` without independent instrument evidence is rejected; a complete violin with its original pickup in the same sentence remains eligible. Native summaries are read before deciding, except explicit instrument-not-included evidence. HiBid auction name/date stay separate from lot identity and appear as context/date in alerts without an invented closing hour. Gumtree seller/location/price and unscoped DOM text cannot prove the brand; legacy unscoped leads remain queued with a primary-identity requirement. Three additional regression suites are required in CI/predeploy, bringing the total to18, with independent review of these paths.
- Live final audit of8bbb47e exposed one wrong Easy Live Auction alert: the Gardiner cream Zeta lot3457 was explicitly Closed (June12,2026), but the primary selector was only recognized on the auctioneer's other domain. Added host-scoped EasyLive `.auction-section .lot-status .status` closure evidence, excluding related/sidebar/carousel content. The real saved page reproduced live before/dead after. Its original message was corrected and reminders stopped with a separate technical closure; no owner-read acknowledgement was fabricated and delivery history was retained. Never claim that this audit had zero false alerts.
- Technical alert closure uses operator_alert_closures, distinct from acknowledged_at. Telegram reminders, push scheduling and pending counts exclude closed alerts; late Pushover responses remain recorded for cancel-by-tag. Replacement starts clear an old closed receipt before POST so an uncertain replacement cannot hide behind it. Regression tests cover live/closed/recommended lots, chat scope, late delivery and cancellation. Release ddb1f16 passed CI and deployed successfully with one running replica/no pending work; the technical closure was verified in production. All prior15offline suites pass, including54quality tests, alongside the new native-card suites.
- Tavily official GET/usage was verified with the ordinary search key. Adds six-hour read-only metering with a strict numeric/plan allowlist (no credentials, account/key IDs or profile); actual key/plan/paygo scopes stay separate from local reservations. Null key limit means no key-specific cap, not unlimited plan credits.80/95/exhaustion warnings use only fresh totals; /resurse dates them and marks stale/error data. No reset timestamp/timezone is invented, no query cap/payment/plan is changed. Exa's documented usage-management API requires separate service-key privileges and reports per-key costs, not balance; none is created or enabled automatically.
- Follow-up after live rollout of994911f: GovDeals detail requests now use the same browser headers as initialization/native collection, including in the shared verifier. A plain-client control got403; identical Chrome-shaped requests got200 for the control and204/empty for three problematic public lots.204 is explicitly unknown/retained with retry, never proof of sold. Alert price context/USD is calculated after primary refresh, including queue recovery. Google matrix no longer has the legacy one-year index-age cutoff; every term/slot/cursor remains, and the original global recent facet stays. Zero-attempt local budget holds are skipped, not healthy-zero searches.
- Apify resource forecast counts actual future local schedule slots through the account renewal, with DST/deduplicated hours/invalid-data checks. It warns once per24hours when the upper bound exceeds remaining included credits. It is not an actual-spend prediction or complete account balance, and changes no budget/provider/subscription. Alternative Actor pilots remain unactivated when scheduled account headroom is insufficient. Free anonymous Facebook GraphQL/HTML/Chromium probes were unreadable (HTTP200 without usable search payload); no phantom working collector was added.
- Owner explicitly requested a persistent goal and later two GPT-6.1 Terra High researchers (USA/Europe, EastAsia). Requirements and acceptance are in docs/goal-elite-search-2026-10-27.md; adoption decisions for ALL8repos are in docs/resource-adoption-2026-10-27.md. Recent-sale evidence for new-source selection must be within2years, maximum3 (since2023-10-27); this is NOT an active-listing or manufacturing-year cutoff. No existing source is removed; Yahoo remains excluded.
- Work in this patch separates scheduled/core, auxiliary and free queue work. Exa/Tavily reservations atomically include cost, lane and page counters; aggregate rolling limits remain unchanged. Extra work only receives surplus above the complete31-day core plan. Unknown historical costs remain reserved and conservatively limit extras. Core keeps its original daily allowance; auxiliary uses separate daily/page counters within the same rolling ceiling. Brave protects all remaining32/day calendar-month capacity. Manual/guarded work must not write the scheduled engine guard. Apify extras additionally require recent account-metering headroom through the actual account billing cycle; uncertain calls are never refunded.
- Real Mercatino incident reproduced: search/category page was labelled live. It now expands to25individual links from the saved public page; the parent is not a product and all children stay durable, including sparse titles. Product recommendations cannot turn a genuine item into a collection. Host-scoped Mercatino/Thomann individual routes are recognized; Biete on a real Thomann item is sales evidence. Existing full-description, multilingual, vintage/model preferences and Strados eligibility remain.
- Facebook targets persist before POST; unexpected returned IDs cannot replace a requested candidate. Missing/no_items/incomplete details retain the candidate with18/36/72-hour backoff; uncertain POSTs retain their cost and candidate lease. Cache schema and two detail slots remain. Normalization supports the observed alternative url/title/priceValue/imageUrl fields and nested descriptions, but no Actor replacement is claimed.
- A bounded free detail worker runs every10minutes,12claims/45seconds/concurrency3, round-robin across due web/native detail namespaces. It yields around10/22 and never invokes search engines/Actors/paid extraction. It uses the existing durable outbox, primary verifier and alert pipeline. Resource data distinguishes saved/due/never-claimed candidates. Queue age is not proof of unverified violins.
- Compact candidate decision journal (roughly50k events) provides per-URL history in /verifica; malformed inputs/journal failure cannot stop discovery. Existing receipts still control explicit acknowledgement, retries and Telegram/Pushover stops. Primary scoped Product/Offer Microdata adds structured evidence after JSON-LD, excluding recommendations; Retry-After accepts HTTP dates without introducing billable POST retries.
- Independent review fixed additional defects before publication: incomplete Facebook details never overwrite discovery identity; cached account headroom subtracts later/uncertain reservations; notification retries use the free queue lane. Telegram429 persists cooldown without a long sleep; an already-accepted receipt reconciles interrupted outbox batches without a second message. Worker verification enqueues for the next minute delivery job instead of holding the search lock while sending. GovDeals incomplete/empty API is unknown, not dead. JV4 supplements identity/preferences/OR groups; historical direct rotation remains unchanged.
- New Gardiner Houlgate direct collector: actual Railway HTTP403 recovered by existing anonymous Chromium, calendar200 and archive catalog200/20lots. Upcoming December calendar currently has two unpublished previews. All catalog pages/lots remain durable; no title-only rejection, priority/fairness batch12, deferred pagination and explicit partial-layout failures. Past sale dates/SoldFor remain closed; future published primary lots qualify without inventing a precise auction closing time. No proxy/login/new dependency/paid request required.
- Readiness/startup use the last completed scheduled/core cycle; manual/cache-only cycles cannot mask a missed10/22 run. Legacy rows are not rewritten and qualify only near a historical local schedule slot. `/status.last_cycle.work_kind` labels new cycles. Account-meter frontier is sampled BEFORE the usage GET so concurrently launched/settled jobs remain conservatively counted.
- Local validation: prior15offline suites and read-only predeploy checks pass; tests.test_search_quality has54incident tests and is required in CI/predeploy.994911f and8bbb47e passed GitHub CI, Railway predeploy, live startup/readiness and full auxiliary cycles; scheduled guard timestamps were unchanged. ddb1f16 also passed CI/deploy; actual Tavily metering was checked without exporting credentials, and a new27-table snapshot passed isolated restore. Native-card releases30a4f0f and03a6c2f passed CI/deploy/full guarded cycles.0333471 passed CI/deploy and a read-only existing Apify dataset check, with no new job or scheduled guard change; partial dataset errors remained explicit. Natural scheduled fresh-provider verification remains outstanding. Guarded Actor comparisons remain unactivated while scheduled account headroom is insufficient; do not bypass protections or mark the persistent goal complete prematurely. Source readability now is not a permanent access guarantee. No live TEST was added. outputs/ and production evidence are excluded from Git and Docker build context.

## October 26 — fresh-run primary-offer audit and access recovery

- After the normal UTC day reset, a reserved live Exa Gumtree probe returned source=crawled and explicit '#0ads for jazz standard violin',$0.001; native/Chromium still247. Adds the identical-query Exa text+links route only after both fail, maximum6pages/day/186rolling ($0.186/31days). Explicit count plus item links determine complete/partial; unknown/challenge never healthy-empty. Together with primary20pages/day,Willhaben20/day and original six Exa queries/cycle, planned maximum is$7.750/31days,$0.250/day under unchanged$8/.25 caps. Shared dollar/page-count reservation is atomic; failed pre-reservation does not consume phantom page slots. No source/model/query removed, no new paid provider.
- End-to-end guarded audit on5d30c9b: HTTP200/readiness200,131.41s,20active modules/8,070raw/0new/0sent, all scheduled provider guards unchanged and seven technical closures still stopped. Exa's real local UTC-day reservation reached$0.250 after additional manual probes; Willhaben live fallback was blocked by that cap, not reported as recovered. New page-count/shared-dollar reservation is atomic: an unavailable dollar budget cannot consume unbilled page slots. Limits unchanged. Gumtree browser retried both plus and percent20 encodings on the new container; both returned247. Browser fallback is best-effort, not a guaranteed fix; preserve this unresolved access evidence.
- Follow-up proof: Exa Contents text+extras.links recovered actual relative Willhaben URLs (eight duplicate links, two distinct ads), including Zeta violin1363838209. Adds live fallback on the identical ten Willhaben queries only after native failure, using620pages/31days and20/day in the same Exa$8/.25 caps. Real URL links are deduplicated/host-checked; slug is preliminary identity only, full item description remains checked at delivery. Result count must be explicit; fewer links than the site's first30 results remains PARTIAL, never healthy-zero. Native HTTP and all keywords/category queries remain. The two Exa content budgets together add maximum$1.24/31days to planned$6.324 search reservations ($7.564 total), at most$0.244/day. No proxy/subscription. Live Exa extraction also supports Willhaben item details. Heritage still returned403 through Exa in the probe; fallback is an attempt, not an access guarantee.
- The genuine01:18 Bucharest fresh run on330c32e completed149.58s, attempted16Brave/16Tavily/6Exa/2Facebook queries and preserved every scheduled guard. Ten messages were delivered; audit found seven inappropriate alerts: two Equipboard gear catalogs, an explicitly seller-closed8notes thread, and closed OfferUp/Heritage/Gardiner/Invaluable offers. Technical closures have separate reasons and are not owner-read evidence. Old-but-still-buyable Reverb2673122 and two eBay offers remain eligible; no age cutoff introduced.
- Host-scoped catalog and primary closed-status checks cover the actual errors, including matching the8notes seller's signature and preserving subsequent explicit new offers. Gardiner share-email action URLs canonicalize to the actual lot before fetching and deduplication. Unknown/access-blocked real violins remain eligible; no score gate, query removal or global forum exclusion.
- Anonymous Chromium retries the identical Gumtree search only after native247/403/unrecognized content; only parsed cards or explicit0ads recover health. Same eight queries, no proxy/login/CAPTCHA. Browser lifecycle and navigations are bounded. Offline tests mock browser fetches, including in the Playwright-enabled deployment image.
- Existing Exa Contents provides live-only fallback for blocked Heritage/OfferUp/Gardiner/Invaluable primary pages. Official build-with-exa skill reread in full; top-level text/includeHtmlTags, maxAgeHours0,20s livecrawl timeout. A200 response must also have matching successful status/source=crawled and matching URL.15min cache avoids duplicate checks. Up to20pages/day ($0.020),620/31days ($0.620), shares the unchanged$0.25/day/$8 rolling Exa cap; six original queries/cycle retain planned$0.204/day. No summaries/highlights billed on this endpoint. Failed/cached-only extraction keeps unknown, never hides a violin.
- Owner reaffirmed JazzFusion/JV5 Reverb103084523 as a preferred example and explicitly clarified that1993 is NOT a keyword or priority condition. Offline regressions verify identical Jazz/JV priority with any year/no year, the other JLP/JV aliases, audible delivery, no numeric relevance badge and no sunburst-only condition. Example now sold per Reverb API; do not resend as active or call it a proven JLP signature model.
- Owner completed one-time$5Brave top-up. Observed balance$5.92, automatic reloadOFF; paid monthly usage ceiling$1 above$5free enables purchased safety reserve, no subscription/recharge. Do not buy more without approval.

## October 26 — owner explicitly requested fresh discovery now

- Adds authenticated `POST /search?fresh=1` for the owner's requested fresh validation. Default cron, startup and ordinary search behavior stay guarded. Only the per-cycle time guard is bypassed; scheduled guard timestamps are never advanced by the extra test. All spending reservations remain active, cursors advance for queries actually spent, and the real process lock/delivery pipeline is used.
- Brave's extra manual run has a separate16/day ceiling; the normal32/day allowance is preserved, with the same shared1000/month ceiling. Tavily/Exa retain their rolling/day spending caps; Apify keeps its5USD cap and a separate manual-discovery time guard. Repeated fresh triggers cannot obtain unlimited credit. An extra run spends real credits, distinct from regular monthly forecasts.
- Every engine logs/counts actual attempted discovery queries (including the two Apify search URLs), separately from general HTTP/detail/cache work. `/status` source details retain these counts and manual_fresh mode. A fresh-mode label is not proof every provider succeeded; query counts and errors decide.
- A real reserved Google probe returned403 PERMISSION_DENIED: "This project does not have the access to Custom Search JSON API." Official Google docs confirm closure to new customers and existing-customer retirement Jan1,2027. Code now distinguishes API_PROJECT_NOT_ELIGIBLE from depleted credits and never claims a key rotation can restore eligibility. Google remains configured/queried; no source removed.
- A one-time follow-up in this chat is scheduled for26Oct10:20 Bucharest to inspect the natural10:00 run, with no extra searches, quota resets or TEST messages. Current access probes compare Romanian vs Railway routes; blocked source fixes require actual returned/parsed content before claiming recovery.

## Current implementation — October 26, reliability follow-up

- Owner authorized the ordered implementation: contextual filtering, 31-day budget continuity, additive Facebook/US discovery, final offer checks/feedback, backup/monitoring. Preserve all searches except explicitly removed Yahoo Japan. No new subscriptions, recharge, proxies or region moves.
- Explicit equipment bundles identify the independently named Zeta instrument before checking another brand/accessory, preserving Yamaha amp and Synthony bundles without accepting Yamaha violins with Zeta pickups. Studio Zeta furniture is rejected; actual instrument evidence remains eligible.
- Apify terminal `usageTotalUsd` from authenticated metadata reconciles the separate `apify_costs` table without overwriting original job caps. Unknown POSTs/costs retain their entire reservation; later costs never decrease the recorded amount. Periodic GET-only reconciliation revisits old costs. Monthly local cap is $5; observed real runs were $0.062 discovery/10 results and $0.0124 details/2 items. This does not guarantee future pricing or account balance.
- Brave 1000/month,32/day preserves16/cycle in 31-day months (992). Tavily keeps original8+6/cycle and adds2 Marketplace queries; local1000/31 days,32/day. Exa keeps4 and adds2 Marketplace queries ($6.324/31 days conservative reservation, within existing$8/.25 daily caps). Twenty US index-search regions/all shared model codes augment, never replace, the original two Apify region URLs and two-detail budget. Public eligible FB leads enter the existing detail queue. Index coverage is not complete native Marketplace access.
- New direct alerts and price-drop alerts verify the primary offer. Confirmed ended/non-sale is withheld; access247/challenge/login returns unknown before changing identity. Clearly identified violins remain eligible when access is uncertain; weak snippets stay durable. Interrupted checks survive for delivery retry. No relevance score gate or new live TEST alerts.
- New per-message feedback buttons persist not_violin/ended and stop only that alert, including Pushover cancellation. They never create automatic global exclusions.
- Daily online SQLite backups include WAL, gzip, mode600, last10, and isolated restore/integrity verification before atomic publication. Copies remain on the same Railway volume. Railway UI explicitly gates native backups/schedules behind Pro; no upgrade and no production restore performed. Off-volume recovery remains outstanding.
- `/search` and `/status` fail closed without SEARCH_TOKEN; header only, constant-time comparison, no token query parameter. Public `/health/ready` exposes only ready/stale after 90min grace for the latest 10/22 Bucharest search including DST. Hourly external read-only GitHub Actions monitor is configured via public ZETA_HEALTH_URL repo variable; no Telegram/Pushover/provider secrets go to GitHub. GH scheduling/notification preferences and 60-day public-repo inactivity limits apply.
- Follow-up: the legacy retry test now mocks availability instead of using live example.com; CI on9349137 passed all14 suites. Direct-offer provenance is persisted before enqueue and reapplied to historical delivery queues, so a restart cannot turn an unfamiliar native item route into a non-sale.
- Offline validation: all14 suites pass (new operations suite7); extended finite audit400 labelled cases has zero current mismatches,1600 score checks,40/40 mocked delivery after14 transient failures,1000/1000 persisted queue recovery. Baseline2be9a1a had3 contextual mismatches. This is not measured real-web recall or physical phone sound verification. Live deployment/running verification must be recorded separately after rollout.

---

## 1. WHAT THIS PROJECT IS

A Python bot that:
- Runs on Railway.app (container, always-on, restart policy "always")
- Scrapes global online marketplaces twice daily at 10:00 and 22:00 Europe/Bucharest (DST automatic)
- Detects NEW Zeta electric violin listings (dedup via SQLite)
- Sends Telegram alerts to a single user (Vlad, owner)
- Also exposes HTTP endpoints: `POST /search` (manual trigger), `GET /health`, `GET /status` (dashboard)

Non-goals: web UI, multi-user, real-time, mobile app, other instruments (no 
standalone violas, cellos, basses, mandolins — violins only; explicit mixed auction lots containing violins are allowed).

---

## 2. CURRENT STATE (2026-10-05 code audit; historical notes follow)

### October 25 — owner explicitly removed Yahoo Japan (supersedes preservation notes)
- Owner requests Yahoo Japan be removed, not repaired. Removed its direct collector, Yahoo/PayPay Fleamarket site targets and Yahoo-specific startup/proxy probes. Shared source policy rejects Yahoo Japan URLs and known Yahoo auction proxy routes before detail HTTP and delivery, including previously queued hits. Queue history is retained but excluded work cannot consume other sources' detail slots.
- Historical Yahoo stats remain in SQLite but no longer appear as active source coverage. All other sources, Japanese vocabulary, model/priority aliases, budgets and 10:00/22:00 Europe/Bucharest schedule remain. The coverage contract has exactly this explicit source/domain exception; do not restore Yahoo without a new owner instruction.

### October 25 continuation: Willhaben/Gumtree repairs and redundant discovery
- Resumed after completing the requested US-source research first. Reviewed and applied the previously parked retry/extra-Tavily changes; the parked patch is a historical artifact, not an outstanding implementation.
- Willhaben's numeric category 2001 was PlayStation games despite its misleading instrument slug. The verified music category is `musikinstrumente-noten-6540`. All eight historical German keywords now search globally, plus two category-scoped Zeta/Strados queries. No previous keyword was removed. Missing/invalid Next search data is an access/layout failure, not healthy zero inventory.
- Gumtree's current outer card is a div carrying `data-q=search-result` / `data-testid=rh-standard-card-listing`, with the article inside its anchor. Both this format and legacy articles are parsed, with full available descriptions, prices, location, image and deduplicated genuine item URLs. A recognized `0 ads` page is distinct from an unparsed/challenge page.
- Live read-only probes: Romania parsed 20 Gumtree cards and two Willhaben music results. Railway returned Willhaben 403 on both correct/global routes, but Gumtree 200 with current cards on both public routes. These are point-in-time access observations, not proof of permanent recovery or 20 violins.
- The shared verifier now recognizes both platforms' dedicated item routes with host-scoped patterns. This lets strong identity hits enter the ordinary explicitly unverified alert path during a detail-access block; weak snippets remain durably deferred. Primary item bodies replace snippets when reachable.
- Thirteen local CI suites passed; marketplace parser/access regressions are required in CI and predeploy. All historical coverage-contract checks still pass. No live TEST alert was added.
- The first live continuation cycle exposed a new false positive: Gumtree Studio Zeta / Modernist coffee table. Furniture/vehicle object evidence now defeats that name collision while explicit violin identity, multilingual descriptions, string configurations and genuine bare `Zeta Modernist` remain eligible. Its reminder was technically closed with a separate reason record; closure is not owner-read proof. Four bounded Tavily Basic probes returned HTTP 200 but no confirmed new violin; the index backups do not establish complete Willhaben/Gumtree inventory coverage.

### October 25 live precision and coverage audit (after 22:00; supersedes earlier confidence claims)
- Owner explicitly requires priorities to supplement all existing coverage. Baseline is `61e0729` (before today's nine commits), not merely the last commit. All 22 historical collectors, 12 site groups, model names, string variants and old languages remain; Tavily/Exa add two collectors. Schedule and existing Brave/Apify caps are unchanged.
- Earlier additive keyword groups lengthened the finite matrix/direct rotations at a fixed request count. Corrected: original direct-market schedule and ten-group Google/Brave matrix cadence are preserved. New JV5/JLP4 remain in identity and widened OR queries; additional aliases/preferences/multilingual groups use six EXTRA Tavily Basic calls after its original eight, with a separate cursor. Defaults: 14/cycle, 28/day, <=868/31 days, within existing 28/day and 900/31-day guards. Two extra slots specifically search the Willhaben and Gumtree indexes while direct 403/247 access remains reported; this is indexed coverage, not a proxy or proof of complete site access. Exa's four queries and all original providers remain. Never replace ordinary model queries with a preference-only query.
- `tests.test_coverage_contract` compares against a fixture extracted from baseline: historical collectors, sites/aliases/languages, 96 direct-market date/language/limit cases, Apify regional samples and a complete 120-combination Brave matrix. Included in CI and predeploy. No tests call real marketplaces or messaging APIs.
- Live 22:00 run exposed precision bugs despite the offline recall benchmark: a Reverb `/en-nl/item/76052769` ended listing bypassed the two-letter-locale API matcher; seven unrelated GovDeals/AllSurplus results borrowed Zeta text from recommendations when primary API initialization failed; a 2dehands Jean-Luc Ponty CD borrowed instrument biography text. Actual primary content replaces search snippets, localized Reverb/GovDeals routes and alias dedup are supported, and CD-category evidence is scoped to the observed Belgian platforms, preserving explicitly miscategorized violins.
- Missing primary identity plus inaccessible detail is deferred in SQLite (not marked seen or silently deleted); strong Zeta title/model/category candidates can still alert with an explicit unconfirmed-availability heading. All delivery retry paths (minute tick, full-cycle pending recovery, and queued price drops) share the same primary-identity policy after detail refresh. Generic primary pages without `<main>` retain their own item body when an h1 identifies the page. No score threshold was added.
- GovDeals initialize now sends browser headers even when called by the shared verifier's plain HTTP client. Read-only probes from production confirmed 370/12180, 2328/7913, and AllSurplus 16845/10337 all ended; the first is the old mixed Zeta lot. This fixes a request-header mismatch, not all possible future platform access failures.
- Apify details prioritize one matching JLP/Jazz/JV/burst candidate while the other slot serves the oldest eligible identity tier. Strados retains normal audible delivery and a fair detail slot. Jazz/JV is a textual model preference, NOT automatic image recognition or proof of actual bridge/authentic vintage.
- Live TEST accepted by Telegram and Pushover; owner says alerts arrived and pressed Am vazut. The specific new TEST receipt was NOT acknowledged within its five-minute window; cleanup cancelled it. Do not claim this latest live acknowledgement test passed. Earlier documented live acknowledgement did pass. Offline restart/retry/ack tests pass independently.
- Wrong/ended alerts had reminders/Pushover technically closed while retaining delivery history. This is NOT evidence the owner read them. Audit records distinguish technical closure where added. Do not send more TEST messages merely because a run is being inspected.
- Apify scheduled run QbunGWimUAwtHFaTb: SUCCEEDED but 5/6 internal requests succeeded, one dataset error `Empty or private data`; cost $0.062. Details 9CrxGVUpqUzECUOji: 2/2 succeeded, $0.0124. No evidence of exhausted Apify credits in that run. Existing task inputs are overridden by bot API requests; dashboard-only keywords would not configure scheduled collection.
- Brave dashboard: 800 successful October requests, $4 free credit consumed, $1 remaining, $0 out of pocket; free grant refresh November 1 UTC. Auto-reload was OFF and remains OFF. Account now has enabled Free-credits-only usage limit and an additional $2 balance warning alongside the existing $1 warning. Neither changes the bot's 16/run plan. Do not infer actual account balance from the bot's older local reservation ledger.
- Apify/Brave MCP tools are not exposed in this chat (ALL_TOOLS and plugin search checked); existing Apify authenticated API was used within Railway without exporting credentials, and Brave account UI was used. Do not claim MCP calls were made.

### Owner-requested performance/recall audit (October 25, before 22:00)
- Owner supplied a photo of the finger-like bridge and now explicitly deprioritizes Strados. A primary title/model labelled Strados does not receive the JLP/burst priority badge even when sunburst, and Telegram labels it low-interest. It remains eligible and is delivered through the same reliable alert flow. Do not automatically infer the bridge type from an image: no visual classifier is deployed. A Strados neck mention in a Jazz violin's description is not treated as its model. The manufacturer's bridge documentation confirms the finger design; current products can offer different bridge choices, so model, finish and actual bridge are separate evidence.
- Owner reiterates JLP/sunburst priority must never exclude other used Zeta models. Audit covers recognition, score independence, persisted delivery/retries and acknowledgement, separately from inaccessible external inventory. No test can establish that every unobserved external listing exists in a provider's index.
- Four additional synthetic but realistic positive examples reproduced false negatives: included case "only has minor scuffs", bow "only needs rosin", display stand "not for sale", and a bare Zeta title with string configuration plus included pedal in the body. Intent handling now distinguishes these accessory-condition/stand statements from an accessory-only sale; explicit case-only/bow-only/for-parts and instrument-not-included statements remain rejected. Joint title/body identity clauses protect the configuration-only body. All eleven offline suites pass, including 17 identity tests and their subcases. No sources, search limits, schedules or paid-provider caps were reduced.

### Multilingual identity recall and owner priorities (October 25, evening)
- Owner explicitly requires recognizing real Zeta violins without a literal English instrument word; prefers vintage Jean-Luc Ponty/JLP and sunburst finishes, while retaining other used Zetas. These priorities are not eligibility filters. Model dictionaries now include the verified JV5 (Reverb archived item `97447559`) and JLP4 (manufacturer specification). Shared discovery retains existing queries and adds JLP/burst and Chinese/Korean/Greek/Turkish terms within unchanged request caps.
- Identity combines title, complete available description and the primary product's structured brand/model/category. Brand+recognized model or string configuration can identify a violin without an instrument noun. Model code+violin evidence can span fields; bare codes/artists remain insufficient, protecting the aircraft/recording regressions. NFKC handles full-width text. Category evidence uses instrument leaves, not violin cases/strings. Reverb search and API verification now retain make/model/category/finish; verified primary JSON-LD products retain brand/model/category. Identity does not assert authenticity or live availability.
- Removed the 300-character description cut before classification from all active adapters that applied it; Reverb/web structured-offer verification also retains the full description available in its bounded page response. Dedicated item descriptions or a scoped main item body enrich web hits; footer/recommendations are excluded. A clean instrument identity clause in the body no longer loses the listing for an included pedal or receipt copy. Explicit instrument absence, accessories, new stock, sold/ended listings and other instrument/brand protections remain.
- Apify's incomplete discovery cards with plausible brand/model/instrument evidence can reach its existing detail stage rather than being rejected for missing identity. Known-identity candidates keep priority, two details/run and all monetary guards remain. Only full verified live eligible details enter notifications. No extra Actor, query cycle or live test alert was launched for this correction.
- Telegram adds `PRIORITATEA TA` when JLP or burst is mentioned in title/description/model/finish. It does not claim every JLP-preamp mention is an authentic signature violin. Misleading numerical relevance remains absent from user notifications and is not a filter threshold. Alerts/acknowledgements/Pushover use the existing delivery flow.
- Follow-up reproduced another multilingual false negative: Latin brand/model touching Asian script (`ZETAバイオリン`, `ZETA小提琴`, `JV5バイオリン`) failed Unicode word boundaries. Shared NFKC normalization now inserts boundaries only at Latin/digit ↔ Japanese/Chinese/Korean transitions, retaining whole-word protections within Latin text. JLP priority uses the same normalization. This does not make `ZETABETA` a Zeta brand, and Yamaha remains rejected.
- Verification: reproduced 18 failed assertions before the main fix plus the script-boundary failures; all eleven offline suites now pass, including 16 identity tests with multilingual subcases, 13 Apify tests and 17 notification tests. New identity suite is required in CI and Railway predeploy. Public read-only Reverb API confirmed the real JV5 metadata and `state=ended`; this archived identity fixture must never be announced as a new live violin. No production DB or secret changes. Remaining external access errors are not relabelled fixed.

### Independent discovery and emergency escalation (October 25, follow-up)
- Live activation verified October 25: owner saved all four Tavily/Exa/Pushover secrets directly into Railway and applied them in the dashboard. Deployment `bc096598-8ea9-46cd-bf6b-02c79c18ec62`, code `df2cece`, is SUCCESS with one running replica, no pending environment work, health 200 and next search 22:00 EET. The previous deployment spent several minutes after successful predeploy checks, then advanced naturally; an abort dialog was dismissed, no deployment was aborted. Never export credentials from Railway to local files/chat.
- Native provider smoke tests made one successful real request each: Tavily returned 19 raw pages, Exa 10. These are not counts of confirmed new violins. Billable requests were reserved in the live ledger; temporary SQLite state isolated test cursors/guards, leaving the scheduled search budget/guard available. Pushover validated both credentials and a registered device.
- Owner explicitly requested live Telegram AND Pushover alert tests on October 25, superseding the older prohibition for this specific test. Sent exactly one clearly labelled TEST message per channel, no sale claim and no listing-history entry. Owner confirmed receipt in both apps and pressed Telegram's Am văzut. Persisted acknowledgement, cleared Telegram reminder/escalation times, and Pushover remote stop by the production callback flow were all verified true before test cleanup. Zero unacknowledged Telegram alerts remain. Test-only fallback cancellation was also accepted; no test remains scheduled. Do not send further live test alerts without an owner request.
- Official provider skills reviewed on October 25: Tavily agent-setup + tavily-best-practices, and Exa `build-with-exa` v0.3.0 via the owner's exact `npx skills use` command. Complete output was captured and supporting references read from the returned directory. Application runtime remains native async REST; no local CLI is used by Railway. Exa uses `/search`, Auto and highlights; its rotating site groups are natural-language source preferences instead of `includeDomains`, preserving the ability to find other sites. The explicit ten-result limit is a product cost decision ($25/month total), not SDK boilerplate. No categories, date windows, summaries or research-agent calls are added. Two offline regressions cover unchanged keyword evidence, source preferences and acceptance of an outside-domain violin. Real provider authentication/search checks were performed after the owner applied the keys; see the verified activation above.
- Adds optional Tavily (8 Basic queries/cycle; no auto-Advanced/answer generation) and Exa (4 Auto queries/cycle, 10 results + highlights) alongside every existing collector. Both rotate all shared vocabulary and domain groups with independent persistent cursors. No date cutoff excludes older active inventory. Local atomic reservations precede HTTP, including uncertain responses: Tavily 900 credits/31 rolling days and 28/day; Exa $0.017/request, $8/31 days and $0.25/day. Ten-hour guards persist. No new subscriptions/recharges/proxies are purchased or activated by code. Owner entered the keys directly into Railway; do not handle/export secrets. Configured does not prove live search success.
- Adds a durable SQLite detail queue for Craigslist (same 150-page cap), GovDeals/AllSurplus (30) and each search engine (60). Claims persist with a 20-minute expiry, a quarter of slots serve oldest due work, remaining slots prioritize strong signals. Deferred pages survive a disappearing index hit and restarts. GovDeals no longer truncates descriptions at 1200 characters or stops later search pages/queries when its detail cap is reached. Search snippets missing identity can reach actual-page verification; final classification still rejects unrelated products/articles. Verified new web hits enter the existing delivery queue before returning to the sender.
- Optional Pushover emergency escalation shares the explicit acknowledgement table with Telegram. First after 10 minutes without confirmation, or immediately when Telegram delivery fails; emergency repeats at 120 seconds for one hour (30 repeats, below provider ceiling), then renews until acknowledged. Remote receipts and uncertain sends persist; cancel-by-tag prevents intentionally overlapping replacement emergencies, including after a lost POST response. Either app's acknowledgement stops both; remote acknowledgement is polled each minute. Separate minute scheduler jobs prevent one provider's network delay blocking the other channel. No public webhook. Old phase-one/historical alerts are not backfilled for Pushover.
- `/resurse` and authenticated `/status.resources` expose local reservations, provider access health, backlog and cached real Apify account usage/plan fields; account metering is read-only at most every 6h, never starts an Actor. 80%/95%/exhaustion/access warnings have separate persistent delivery keys; new critical failures bypass an earlier warning's daily dedup. Account usage ceiling and included plan credits are not called free-credit balance. Failed metering retains dated previous values and its error.
- Added offline suites `tests.test_search_reserves` (18) and `tests.test_pushover` (13), plus persistent-deferral Craigslist regression (17 total). All ten local suites pass. CI and predeploy include the new suites. Tests use temporary DBs, fake credentials and mocked HTTP, never real violin/Telegram/Pushover alerts or paid discovery. Search-page deadlines retain completed checks instead of dropping the entire batch when one page hangs; cancelled checks remain leased for recovery. Positive verified hits enter durable delivery before their detail claim is rescheduled. Commits `9f7d515` and `df2cece` passed CI; live activation and owner-authorized alert verification are recorded above.

### Explicit Telegram acknowledgement (October 25)
- Owner confirmed the missed violin was Reverb item `103084523`, "Zeta jazz fusion 5-string violon (JV5) 1993 – NOIRE". Production `alerts` records it delivered on October 20 at 07:00:11 UTC (10:00:11 Bucharest); that cycle's summary is 1 new / 1 sent. This was a noticed-alert failure, not evidence that Reverb stopped searching. Telegram acceptance does not prove phone display or reading.
- New violin/price-drop alerts use a prominent Romanian heading, direct listing button and explicit **Am văzut** confirmation. Telegram Bot API does not report read status. A dedicated persistent `alert_receipts` table starts reminders only after a successful Telegram response. First reminder after 10 minutes, then every 30 minutes until confirmed, including after restart. Opening the listing does not acknowledge it. Previous delivery history is not retroactively treated as unread.
- Callback updates are enabled, restricted to the configured chat and committed before advancing the polling offset. Acknowledgements survive retries/restarts and cannot be reset by a delayed send result. Reminder claims have a persisted lease; each event (new listing, new auction deadline, price drop) has its own stable identity.
- The one-minute notification job retries durable unsent listing/price-drop queues separately from search collectors. Search lock prevents overlapping queued deliveries, and reminders keep working while searches run. It makes no Brave/Apify search calls. Normal reports are silent, name actual broken sources, distinguish queued messages from no discoveries, and show Bucharest time. Violin alerts/reminders explicitly request sound; device mute/Focus settings remain user-controlled.
- Telegram HTTP 200 with `ok:false` is a delivery failure; transport errors are logged by type without token-bearing URLs. Source queries, scheduling, quotas and used-instrument rules are unchanged. Reverb retains full descriptions so brand evidence after character 300 can be classified. Gumtree's known 247 anti-bot response is now an access error, rather than a healthy empty market.
- October 25 production diagnosis: Google lacks API project access (403), Willhaben blocks server access (403), Yahoo returns a JS loading grid / unverified 404. These external access problems are **not fixed or disabled** by notification changes. Shopify keyword/collection coverage is currently healthy. Memory ~0.15GB and low CPU do not indicate resource exhaustion.
- Owner denied changing @zetahunter_bot's promotional Russian display name; getMe confirmed it. Owner revoked the token and entered its replacement directly into Railway (never chat or Git), then explicitly approved applying that single staged variable. Old token returned 401; replacement getMe returned true and @zetahunter_bot. Display name restored and read back as Zeta Violin Hunter. Do not regenerate/enter credentials through automation.
- Offline tests: `tests.test_notifications` (16) and `tests.test_reliability` (56), plus all existing suites. Both run in CI and the predeploy gate. No live test alerts or extra paid collection runs.
- Commit `8168021` passed all eight CI suites and deployed as `72a86893-8646-4009-983a-d6414fcad9e2` (SUCCESS). Health returned 200; startup search skipped after the 08:00 UTC cycle, preserving the next 22:00 EET search. Runtime status confirms the 10/30-minute reminder settings and zero historical alerts imported as unread.
- Follow-up research is in `docs/search-research-2026-10-25.md`. It separates bot reservations (Brave 624/960; Apify $2.86/$4 UTC October) from Apify account usage (~$3.81, October 5–November 4, account usage ceiling $10, not a free-credit balance). It inspects concrete upstream queue, change-monitor, RSS, parsing and search-router code. New providers/apps remain research candidates, not active integrations. No new accounts, subscriptions or proxy purchases.

### Source-health correction (October 12, owner requires preserved discovery coverage)
- Production is running: October 12 10:00 Bucharest cycle searched 20 sources and delivered one Reverb alert. Brave, Facebook and Craigslist were healthy. Google 403, Willhaben 403, Shopify 429 and Yahoo 404 were the four reported source issues.
- Yahoo search pages return 404 for absent exact matches, with the echoed query, Yahoo search title and Japanese empty-result notice. Only that verified response shape counts as a healthy search; real missing pages, wrong routes, unrecognized bodies and access blocks remain errors. Partial keyword cards on those pages are now parsed and passed through existing instrument filters rather than discarded.
- Shopify retains every existing store, collection and keyword query. Requests to each store are spaced by 1.5 seconds to reduce bursts; a failed keyword does not stop later keywords or other stores. There is no reduction in query counts, budgets, models, filters or scheduling, and no new paid service. Public Ajax endpoints have abuse prevention, not the Admin API's rate limit.
- Predictive-search descriptions come from `body`, not collection JSON's `body_html`; both are now retained in full. Product type joins title/tags/collection in the used-condition evidence; generic descriptive phrases such as "can be used on stage" do not turn new stock into used stock. Shopify collection HTML/JSON and product Ajax probes still returned 429 from production, while keyword search returned 200. Spacing alone did not remove those collection blocks; retain and report them.
- Some Yahoo responses intermittently contain an unrendered `gv-Skeleton` search grid. A 200 loading shell is a content-coverage issue, not a successful empty market; later queries still run. A subsequent identical broad probe returned 100 auction links, demonstrating intermittent response shapes. No headless rendering or new API service is added in this patch.
- Startup guard defaults to at least the normal interval between daily runs (12h for 10:00/22:00; still configurable). A late-interval deploy after a healthy morning search no longer starts an early paid search that would starve the scheduled evening search through its quota/10h guard. Missing-cycle recovery remains possible after the interval.
- HTTP health errors include the public host. Skipped cycles neither count nor reset real error streaks. Access failures do not also trigger empty-market watchdog warnings. Telegram watchdog/no-change messages acknowledge partial coverage without claiming an entire partly working source returns nothing.
- Default streak scans stop when each actual streak ends, instead of sticking at a 30-row notification milestone. An explicit positive lookback remains supported. A source skipped in the current cycle does not resend a historical milestone warning.
- Google project API access and Willhaben's access block still require a working provider/access route; they are not silently disabled or relabelled healthy. Validate code changes in isolated previews without main/Telegram and record any remaining actual source failures.
- `tests.test_reliability` adds streamed-response, true-404/block, partial-instrument recall, all-query preservation, later-query recovery and watchdog regressions. Production predeploy runs this suite.

### Broader discovery (October 5, owner-authorized after live Telegram verification)
- Craigslist keeps four requests per area: three full-text brand/model searches span all for-sale categories (`sss`), while one searches generic electric/MIDI/four/five-string violin terms within musical instruments. Bare Zeta in all-sale mostly finds tyres/clothing, so the brand query requires instrument/model context somewhere in the indexed text. Generic estate-sale titles are now retained for body verification.
- Posting descriptions are read in full. Missing/blocked/empty/deleted pages are withheld; a real `#postingbody` is required. Estate/garage-sale dates are extracted only from the site's advertised date groups, not from publication timestamps. Past events are withheld even if HTTP 200; absent dates are unverified. Date comparison uses the posting's local UTC offset. This checks advertised calendar days, not the event's exact closing hour or instrument's remaining availability.
- All detail candidates share a hard 150-page cap, prioritizing conclusive instruments and estate inventories. `/status` stores actual areas, candidates and checked/dead/unverified/deferred counts. Deferred candidates may need later coverage; the cap does not promise exhaustive discovery. Eligibility/rejection URLs and reasons are logged individually.
- Shared estate-inventory filtering requires a coherent explicit instrument entry (Zeta/Strados/Jazz Fusion/model code + violin) and preserves full-listing absence/non-sale checks. Unrelated clothing/pedals elsewhere in an inventory cannot veto that instrument. Accessories, disconnected brand/instrument terms and new stock remain rejected. Search-engine Craigslist estate hits also validate advertised event dates. Telegram shows the relevant inventory entry and event day, with shipping/pickup left for confirmation by the organizer.
- Web search adds three US market/used-dealer/estate groups every run, including OfferUp/Mercari/Craigslist, Music Go Round/Guitar Center/Elderly/Chicago Music Exchange, and EstateSales/AuctionNinja/MaxSold. The five auction groups remain. Budgets, guards, persistent cursors and existing Apify caps are unchanged. These are indexed-web queries, not new direct platform adapters.
- Brave requests extra snippets and disables spelling correction so model codes/Strados remain literal. Public documentation currently allows 600 query characters and 75 words; the complete query matrix is tested against both bounds. Per-source status exposes skipped/partial/error/ok, and new cycle source counts exclude guard-skipped collectors.
- Public production probes found Google HTTP 403 `forbidden`: project lacks Custom Search JSON API access. Existing Brave had fetched 316/505 results in recent cycles without errors. No new subscription, account, proxy or API credit was purchased, and the 10:00/22:00 schedule remains.
- `tests.test_craigslist` covers real parser shapes, description tails, event dates/local midnight, false inventory joins/accessories, liveness, hard detail cap and Brave context/limits. It and `tests.test_reliability` also run before deployment, in independent processes, with mock HTTP and temporary state.

### Facebook case / Synthony correction (October 5, after the 22:00 run)
- The owner received item `1807659550262086`, a standalone ZETA/SKB violin case. The initial verification report incorrectly attributed the alert to violin `736411569566188`; aggregate logs did not identify the accepted item. Both original detail records report live=true, sold=false, pending=false, hidden=false.
- Shared filters now reject standalone case titles without requiring "case only", preserve explicit violin/case bundles, and reject descriptions stating that the instrument is not included. Synthony is accessory object language, not homonym noise: MIDI compatibility in the description of a conclusively identified violin no longer rejects it; controller listings remain excluded.
- Apify rechecks queued candidates before buying details and reclassifies all fresh verified cached records using current rules. Main's persistent Telegram delivery dedup still controls alerts; previously rejected cached violins can become eligible at the next regular cycle. Per-item IDs and filter/availability outcomes are logged so eligibility is traceable, without claiming that an eligible candidate was delivered.
- Regression fixtures use only minimal public listing fields/excerpts from the actual 22:00 detail dataset. Verification is offline with Telegram disabled; no extra paid run or live test alert.
- `deploy_check.py` runs the filter and Apify offline suites before the existing private-task API check, failing deployment if any step fails. Each step is an explicit Python subprocess: Railway's direct command parsing executed only the first suite when shell operators were embedded in the pre-deploy string. Tests use temporary SQLite databases and mock HTTP, without touching the production volume or Telegram. This verifies the incident fixes on Railway's Python runtime independently of GitHub runner availability.

### Apify Facebook integration (October 5)
- Owner explicitly authorized connecting the existing Apify Free account to the Railway bot; total target budget is now $25/month. No paid plan or US proxy was purchased.
- `scrapers/apify_facebook.py` replaces the US-egress-dependent Facebook collector when `APIFY_TOKEN` is set. It uses the two private console task IDs as templates and overrides inputs and API run caps; it is invoked by the existing 10:00/22:00 Europe/Bucharest scheduler, with no separate Apify schedule.
- One proven Bay Area/Chicago search plus a rotating query across the four publicly tested city identifiers per round; five cards per URL, details only for locally classified candidates. Four/five-string spelling variants are now in the shared vocabulary for all adapters and web search.
- Atomic SQLite reservations occur before every paid POST. Default caps: $0.065 discovery, $0.02 details, $4 per UTC calendar month. Full caps remain reserved even on errors, so coverage can stop before actual spending reaches $4; the ledger only covers bot-launched runs, not manual account usage. Apify's own credit/billing period is separate.
- Stable Facebook item IDs/URLs, URL dedup before details, persistent candidate queue, 72-hour detail cache, strict live/not sold/not pending checks. Missing availability is withheld. Error rows and terminal partial runs are reported in source health instead of as a clean empty market.
- Run IDs persist before waiting; interrupted known runs resume without another paid POST. Uncertain POST responses are not retried in the same discovery slot and retain their budget reservation. No Facebook login cookies or passwords are used.
- `apify_preview.py` reads existing runs or performs isolated bounded collection without importing main/Telegram or recording delivered alerts. Railway pre-deploy checks access to both private task IDs; optional `APIFY_VALIDATION_RUN_ID` reads a reference dataset during rollout, then should be removed.
- Offline verification: `tests.test_apify` in addition to all existing suites. Secrets stay in Railway Variables, never in Git. Disable with `APIFY_ENABLED=false`; an absent token preserves the previous collector.

### October coverage and reliability update
- Owner approved two runs at **10:00 and 22:00 Europe/Bucharest**, with no new paid services and a $5/month Railway budget. Use `SEARCH_HOURS=10,22`; legacy `SEARCH_HOUR` is ignored.
- Railway service/volume inspected: `DB_PATH=/data/zeta_listings.db` is persistent. Historical cost estimates below are not current billing evidence. Existing `MAX_YEAR=2014` was still set: `FILTER_TEXT_YEARS=false` now ignores unreliable posting/purchase/auction years by default; used-only condition filtering remains.
- `keywords.py` supplies bounded runtime query rotation to every adapter, including dormant ones, with brand misspellings, multilingual violin words, model codes and artists. Craigslist keeps four queries/area via its documented OR operator.
- GovDeals and AllSurplus have public anonymous API adapters (max two pages/query, 30 asset-detail requests/cycle). The frontend public configuration is read dynamically; no API key is committed. HiBid and ShopGoodwill complete four direct auction platforms.
- Google/Brave prioritize five auction groups every cycle, including houses with verified historical Zeta lots: Gardiner Houlgate, Tarisio and Heritage. See `docs/auction-sources.md`; broader discovery covers 22 distinct domains. History selects sources, not alertable inventory.
- `offer_verifier.py` verifies purchase evidence, primary Product offers and auction status. It rejects editorial pages and closed result archives; blocked dedicated item URLs are labelled unknown. GovDeals/AllSurplus and Reverb use their public item APIs. Public URL/DNS checks cover user-supplied links and redirects.
- Search-engine fallback results on directly scraped hosts are retained and URL-deduplicated. Verified search results refresh `/active`. Mixed lots with explicit violin counts are allowed; standalone violas remain rejected. Magazines, reviews, print ads and concerts are rejected.
- Durable SQLite queues preserve failed listing and price-drop notifications. Seen/alerted status is set only after Telegram delivery; missing Telegram configuration is not success. Weekly digest is marked sent only after successful delivery.
- API reservations happen BEFORE HTTP: Google <=96/Pacific day; Brave <=32/UTC day and <=960/calendar month by default. Cursor progress reflects actual attempts. No paid AI, browser service or proxy added. Google CSE retirement on 2027-01-01 remains a migration concern.
- Scraper HTTP health tracks response errors separately from valid empty searches; `/status` includes reasons and filter counts. New `/verifica URL` diagnoses today's availability/filtering/delivery history, not past discovery.
- Mercari numeric prices retain JPY before range checks. Asking-price comparisons require at least five observations of the same model/string group in 180 days; exclude auctions and mixed lots. They are not valuations or sold prices.
- Validation: existing offline suites plus `tests.test_reliability`; CI compiles all modules and runs all five suites. Optional historical live URL probes require `RUN_LIVE_TESTS=1`.

### Live-probe correction (2026-10-05)
The first broadened production probe exposed pre-existing false assumptions:
JV44 also identifies aircraft kits; artist names identify records; Strados may be
used in a misspelled model-car title. Some incorrect alerts were sent during that
probe; the cycle had completed by the time the correction was prepared. Codes/artists now require a violin word in the title;
Strados requires a violin title or Zeta brand. Artist discovery queries include the
local violin word. Current filters also apply when reading active/history lists,
retrying queues and choosing price comparables, without deleting delivered history.
Real probe titles are regression fixtures. Do not restore unconditional code/artist
acceptance from historical §4–5 notes below.

The full follow-up cycle exposed five Japanese artist recordings after a dry
Yahoo search had returned no results. The owner's example is auction
`b1122483681`, a German LP of Violin Summit, not a Zeta instrument. Artist names
are now discovery terms only and never prove Zeta identity, even beside a violin
word; require brand or model evidence. JLP5 is a model code. Title-only CD/LP/DVD
checks use ASCII boundaries and NFKC so Japanese-adjacent/full-width labels match.
Real Japanese recordings and genuine instrument counterexamples are regression
fixtures. Validate subsequent production changes through previews with Telegram
disabled; do not send more live test alerts.

### Historical state (September 2026; superseded where noted)

### Infrastructure
- Deployment status: Active
- Last run: 2x daily at 09:00 + 21:00 UTC (scheduler working)
- Cost: ~$0.38/month actual, ~$1.96/month estimated (well under $5 free tier)
- HTTP server: port 8080, endpoints `/search`, `/health`, `/status` reachable

### What works
- `filters.py` — NEW Prompt 13. Single implementation of §4 keyword lists and §5 logic, WORD-BOUNDARY regex matching (no more substring bugs: "hard shell case" ≠ jacket, "sold as is" ≠ sold, "no defects" ≠ defective). Accepts unique model codes / signature artists / Strados without the brand string (per §4.1–4.2), handles JP (ゼータ/バイオリン) and NL (viool) terms, drops other brands (title only), replicas, accessories (MIDI controllers, covers, pedals), other instruments (cello, bass, viola). `classify(listing)` returns a drop reason or "". Tests: `python -m tests.test_filters` (46 cases).
- `scrapers/reverb.py` — REWRITTEN Prompt 13. Root cause of 0 results was the User-Agent: Reverb's edge returns 403 (HTML) to `ZetaViolinHunter/1.0` and 200 to a browser UA — NO token needed (the Prompt 11 "401 / needs REVERB_API_TOKEN" diagnosis was wrong). Skips non-`live` listings, strips HTML from descriptions, derives seller region from shipping rates (the API no longer returns a shop address). 13 keywords × 2 pages. Verified live: 13 raw → 5 real Zeta violins pass.
- `scrapers/craigslist.py` — REWRITTEN Prompt 13 on the internal JSON API `sapi.craigslist.org/web/v8/postings/search/full` (the same call the JS frontend makes). Area IDs from `reference.craigslist.org/Areas` (413 US + ~55 CA areas, `CRAIGSLIST_COUNTRIES`). 3 broad queries per area ("zeta" msa, "strados" msa, "zeta violin" sss) + local Zeta-signal filter. Verified live: 1404 requests, all HTTP 200, 28 s. Old approach was dead: geo index lists only `www`, RSS is 403, HTML is JS-rendered, JSON-LD items have no URL.
- `scrapers/shopgoodwill.py` — NEW Prompt 13. Goodwill's US auction site via `POST buyerapi.shopgoodwill.com/api/Search/ItemListing` (no auth, description search). 4 broad queries, Zeta-signal filter.
- `scrapers/hibid.py` — NEW Prompt 14. HiBid (largest US/CA estate & liquidation auction platform) via unauthenticated GraphQL `lotSearch` at hibid.com/graphql (the HTML is a JS shell; introspection disabled, fields discovered by trial). Lot URL `hibid.com/lot/{id}`, live bid as price.
- `scrapers/kijiji.py` — NEW Prompt 14. Kijiji.ca via the Apollo cache in `__NEXT_DATA__` (`StandardListing:*`). Verified live: found "Zeta Electric Violin With Case", 795 CAD, Oshawa.
- `scrapers/marktplaats.py` — NEW Prompt 14. Marktplaats (NL) + 2dehands (BE) via the open `/lrp/api/search` JSON API. Verified live: found "Zeta Jazz Violin Viool 5", 2200 €, Gent. Each host records its executed terms and distinguishes a valid empty page from a refused or malformed response. A bad row cannot hide later offers in the same page. Description-only leads require primary verification.
- `scrapers/willhaben.py` — NEW Prompt 14. Willhaben (AT) via `__NEXT_DATA__ → searchResult.advertSummaryList`. Verified live: found "Zeta Geige Jazz Fusion", 6.900 €, Wien.
- `scrapers/schibsted.py` — NEW Prompt 14. FINN (NO), Tori (FI), DBA (DK), Blocket (SE): one parser reading the schema.org `ItemList` of `Product` in JSON-LD.
- `scrapers/gumtree.py` — NEW Prompt 14. Gumtree UK server-rendered tiles (`article[data-q=search-result]`).
- `scrapers/olx.py` — NEW Prompt 14. OLX PL/PT/BG/UA via the open `/api/v1/offers/` JSON API (olx.ro excluded on purpose).
- `scrapers/brave.py` — NEW Prompt 14. Brave Search API, reuses Google's keyword × site-group matrix; skips if `BRAVE_API_KEY` unset. Planned Google CSE replacement for 2027.
- `scrapers/guitar_center.py` — re-enabled Prompt 14 but only runs when `US_PROXY_URL` is set (site TCP-blocks EU datacenter IPs).
- **Watchdog** (main.py `_watchdog`) — NEW Prompt 14. After each cycle, any configured scraper with 0 fetched items for `WATCHDOG_ZERO_STREAK` (3) consecutive cycles, or errors in 2 consecutive cycles, triggers a Telegram warning (repeated every 10 cycles). Each scraper reports `self.fetched` = items returned by the source BEFORE local Zeta filtering, so "site answered, nothing matched" ≠ "site blocked us".
- **Price-drop alerts** (price_tracker.py `update_price`) — NEW Prompt 14. Already-seen listings whose price fell ≥ `PRICE_DROP_PCT` (15%) are re-alerted. `parse_amount()` handles EU/US number formats ("€ 6.900" = 6900, "2,749.00" = 2749).
- **Photos in Telegram** (notifier.py) — NEW Prompt 14. Listings with `image_url` go out as `sendPhoto` with HTML caption, falling back to text.
- **Persistent DB path** — NEW Prompt 14. `DB_PATH` env (all modules use `database.connect()`); point it at a Railway volume so dedup, Google/Brave cursors and price history survive deploys.
- **Craigslist full descriptions** — NEW Prompt 14. The few Zeta-signal hits get their posting page fetched (`#postingbody`, first image), max 20 per cycle.
- **Reverb `make=Zeta`** — NEW Prompt 14. Structured brand filter query added to the keyword list (catches odd titles).
- **HTTP hardening** — `PORT` env honoured; `SEARCH_TOKEN` protects `/search` and `/status` (header `X-Search-Token` or `?token=`).
- `.github/workflows/tests.yml` — compiles everything and runs `tests/test_filters.py` on every push.

### Prompt 15 additions (2026-09-07 evening — "nothing must slip")
- **Description-level recall.** Craigslist now also queries "electric violin" in every area and fetches the posting page of every violin-titled, unbranded posting (cap 150/cycle) to find Zetas mentioned only in the body. eBay requests `fieldgroups=EXTENDED` (shortDescription) and a bare `zeta` query in category 619 (Musical Instruments & Gear). Kijiji, Marktplaats/2dehands (l1CategoryId 728) and Willhaben (musikinstrumente-2001) run bare `zeta`/`strados` queries scoped to their instrument categories. Verified live: found "Violon ZETA", 1300 €, Schaerbeek (2dehands) that keyword queries missed.
- **eBay**: 19 marketplaces (+BE, SG, HK, MY, TW, PH; unsupported ones answer 400 once and are skipped), `X-EBAY-C-ENDUSERCTX: contextualLocation=country=RO` → `ships_to_ro` from shippingOptions.
- **Reverb**: `ships_to_ro` from shipping rate regions (XX/EUR_EU/RO), one retry on 5xx (`BaseScraper.get_retry`).
- `scrapers/shopify_dealers.py` — NEW. Shopify JSON (`/collections/{used}/products.json`, `/search/suggest.json?q=zeta`) for Electric Violin Shop (used collection), StringWorks (pre-owned), Guitar Chimp. Products count as NEW unless title/tags/collection say used/pre-owned/consignment → CONDITION=used keeps only trade-ins. `EXCLUDED_SELLERS` default reduced to the manufacturer (zetaviolins). Mixed-retailer item URLs from web search require first-party used-condition evidence in used-only mode. Preserve uncertain leads in the existing queue. Item-bound sold/out-of-stock evidence applies across providers until a newer first-party availability observation. A used collection can still deliver genuine second-hand instruments.
- **Google/Brave**: Japanese and Cyrillic/Polish/Hungarian global queries added.
- `telegram_commands.py` — NEW. Long-polling `getUpdates`: `/cauta` (run a cycle now), `/status` (per-source health with streaks), `/active` (Zetas seen live in the last 3 days), `/help`. Only the owner's chat id is honoured. No public URL needed.
- `database.py`: `listing_activity` (every live sighting → `/active`, digest, sold detection) and `alerts` (for dedup).
- `dedup.py` — NEW. Cross-platform duplicate detection: Jaccard ≥ 0.75 on title tokens (filler words removed) + price within 12 % vs alerts of the last 60 days → dropped as "duplicate".
- `fx.py` — NEW. Live ECB rates via frankfurter.app cached 24 h in SQLite (`kv` table), static fallback; price_tracker uses it; alerts show "≈ N €".
- **Alerts** show 🚚 "Livrează în România: da/nu", condition, and 🔥 rare flags (Jean-Luc Ponty signature, 5 corzi, MIDI, Tinsley/Ivers).
- **Weekly digest** (`WEEKLY_DIGEST_DAY`, default Sunday, 30 min after the search): active listings, ones gone in the last 2 weeks (probably sold), price stats.
- `diagnostics.py` — NEW. At startup, probes 15 blocked/unknown sites (Yahoo JP, Buyee, ZenMarket, OfferUp, Mercari US, Etsy, Guitar Center, Facebook, Catawiki, Proxibid, LiveAuctioneers, Oodle, Allegro, Ricardo, Wallapop) and logs ok/BLOCKED — the container runs in **Singapore** (verified from the egress log), so this tells which sites could get direct scrapers. `STARTUP_DIAGNOSTICS=false` disables.
- `railway.toml`: `healthcheckPath=/health`.
- Filters: other-brand list extended (Jordan, Realist, Barcus Berry, Skyinbow, Harley Benton, 3Dvarius, Ted Brewer, GEWA, Eastar); model names + Educator, Fusion Legacy.
- Tests: `tests/test_dedup.py` (dedup, FX, Dutch dates) added; 71 filter cases.
- **Still impossible from code**: OfferUp / Mercari US / Etsy / Facebook Marketplace / Guitar Center without `US_PROXY_URL`; Facebook groups (login); unbranded listings identifiable only from photos (needs a vision model — owner declined); Oodle / Gbase / Sweetwater Gear Exchange / The Gear Page (Cloudflare) → Google/Brave only.
- `scrapers/yahoo_auctions_jp.py` — NEW (2026-09-07 evening). Yahoo Auctions JP web search; runs only from non-EEA egress (Railway = Singapore, verified HTTP 200). Broad "エレキバイオリン" query first so the watchdog sees the site alive; auction links are `/jp/auction/{id}` on auctions.yahoo.co.jp; `data-auction-*` attributes preferred; 404 = no results. Parser verified against the real card structure reported in the Railway log (`Product`, `Product__titleLink`).

### Prompt 16 — full audit (2026-09-10, own review + independent Opus review, 43 findings)
Root causes of "something feels off" after 3 days of production, all fixed:
- **CRITICAL — noise/intent applied to descriptions** dropped real Zetas ("comes with a volume pedal", "nothing broken", "copy of the receipt", "cello" in the body). `filters.classify()` now decides on the TITLE first: when the title alone proves a Zeta violin, the body is checked only for homonym noise (Arc'teryx, replica, Zeta-Jones…) and "not for sale" phrases (WTB, case only, for parts…). Object-of-sale words (pedal, cover, cello, copy, sticker, FX, broken…) are title-only, or body-level only when the title is inconclusive.
- **CRITICAL — MIN/MAX_PRICE compared to local amounts**: ¥300,000 > 99999 → every Japanese listing dropped, Mercari/Yahoo could never alert. `_price_in_range` now converts to USD (`price_tracker.parse_price_usd`, live ECB rates).
- **CRITICAL — listings were marked seen before Telegram delivery**: `notifier.send_listings()` returns the delivered ones; `main._deliver()` marks seen / records the alert only for those, the rest stay unseen and retry next cycle.
- **HIGH** — liveness: generic markers ("has been sold", "no longer available", "sold out", "page not found") removed, buy/bid controls on the page = alive; the "redirected away" rule only fires when the path actually changed (was killing every `facebook.com/marketplace/item/…` hit); marker-based deaths go to `liveness_cache` (re-checked after 7 days), only 404/410 and Reverb "not live" are permanent; checks run concurrently (6) under a 180 s cap, in random order (no starvation), budget 60/scraper/cycle, deferred = left unseen.
- **HIGH** — `run_search_cycle` wrapped in `try/finally` (connections closed, stats + watchdog + digest always run); background tasks log exceptions via done-callbacks; scheduled job has `misfire_grace_time=3600` (default 1 s could silently drop the only run of the day); a scheduled run now WAITS for a running cycle instead of being skipped; `POST /search` answers 409 while busy.
- **HIGH** — startup cycle guarded: skipped when a cycle started < `STARTUP_RUN_GUARD_HOURS` (6) ago (deploys/crash loops no longer re-scrape and re-spend quotas — CLAUDE.md §7).
- **HIGH** — Craigslist: `IndexError` on short sapi items could abort the whole scraper (`len(it) < 5` guard, `return_exceptions=True`).
- **HIGH** — watchdog false alarms: guard-skipped / unconfigured cycles are recorded as `raw = -1` and neither count nor reset the zero streak (Google/Brave skipping after a deploy used to look like "0 results for 3 days"). Google/Brave guard back to 10 h so an evening deploy does not block the next 12:00 run; Google additionally enforces a per-Pacific-day query ledger (`GOOGLE_DAILY_QUOTA`, 96) so restarts can never exceed the free quota.
- **MEDIUM** — dedup only annotates ("♻️ Posibil același instrument ca …"), needs ≥ 3 discriminating tokens on both sides and both prices known within 8 %; price-drop alerts only for ids actually alerted; eBay `sort=newlyListed` + 2 pages (100 newest per query/marketplace), 16 supported marketplaces; `NEW_CONDITION_RX` word-bounded (Neuwertig / wie neu / come nuovo = used); `SOLD_RX` only leading/trailing/bracketed SOLD ("must be sold this week" passes); bass/guitar/viola in the title only matter when the title has no violin word; "sealed" removed from shop language; URL validity only rejects site roots and `/search`, `/category`… landing pages; WAL + busy_timeout on every SQLite connection; FX rates cached in memory; caption > 1000 chars goes as text instead of a truncated photo caption; Telegram update offset persisted (no command replay after restart); "no new listings" message now says how many sources answered / errored; `scraper.fetched` reset per attempt; Guitar Chimp products default to Used (used-only dealer); `_is_direct_host` matches exact domains (gumtree.com.au and mercari.com are verified, not dropped); Reddit sets `fetched` and uses `_make_id`; Mercari marks `skipped` when mercapi is missing; digest sent at the END of the digest-day cycle (was a separate job 30 min after start, racing the cycle); egress re-detected at cycle start if unknown.
- **Removed**: `ai_verifier.py` (dead), `tenacity`, `anthropic` deps. CI compiles every module and runs all 4 suites (94 filter cases).
- Known remaining (accepted): `/search`, `/status` unauthenticated unless `SEARCH_TOKEN` is set (no public domain today); DB writes are synchronous on the event loop (short); the 6 disabled scraper files are kept per §2.
- `scrapers/ebay.py` — REWRITTEN in Prompt 2. Now uses eBay Browse API
  with OAuth2 client_credentials grant. Searches 13 marketplaces with 8
  keywords. Requires EBAY_CLIENT_ID + EBAY_CLIENT_SECRET.
- `scrapers/subito.py` — REWRITTEN Prompt 13. Ads live in `__NEXT_DATA__ → initialState.items.originalList/galleryList`, NOT `.items.list` (always empty → the scraper had returned 0 since the Subito redesign). Nationwide search, 6 keywords, no city suffix (appending "Milan"/"Rome" to the query killed results), browser UA, DuckDuckGo fallback removed. Verified live: found the Zeta Acoustic Pro 5-string in Taranto (2000 €, posted 2026-09-03) that the old code missed.
- `scrapers/google.py` — REWRITTEN Prompt 13. Budget `GOOGLE_QUERIES_PER_RUN` (48; 2 runs/day fit the 100/day quota, which resets at midnight Pacific so both runs share one quota day). Each run: 6 global fresh queries (`dateRestrict=w2`, `sort=date`) + a rotating slice of the 6-keyword × 12-site-group matrix (cursor in SQLite → full matrix every 2 runs). 12 site groups now include US (Craigslist, OfferUp, Mercari US, FB Marketplace, ShopGoodwill, Etsy, Guitar Center, Sweetwater, Sam Ash, Music Go Round, Electric Violin Shop), auctions (HiBid, LiveAuctioneers, Invaluable, Proxibid, EstateSales), UK/CA/AU, DE/AT/CH/NL/BE, FR/IT/ES/PT, Nordics/PL/CZ, JP/Asia, forums, CEE, LatAm. 429/403 stop the run AND still mark it (previously the guard was skipped on 429). Image/price from `pagemap`.
- `main.py` core orchestration: scheduler (`SEARCH_HOURS`), concurrency, `filters.classify()` gate with per-reason counters, dedup, per-platform Telegram send
- `database.py` — SQLite dedup with hash(platform:url)
- `notifier.py` — Telegram formatted alerts
- `config.py` — env-based configuration. FIXED in Prompt 3: location exclusion
  uses word-boundary matching (EXCLUDED_COUNTRY_CODES = ["RO"]).
- `scrapers/kleinanzeigen.py` — Playwright headless Chromium, searches German
  musical instruments category (Prompt 5).
- `scrapers/wallapop.py` — public API, Spanish marketplace (Prompt 5).
- `scrapers/leboncoin.py` — httpx + __NEXT_DATA__ JSON, French marketplace (Prompt 5).
- `scrapers/mercari_jp.py` — mercapi async wrapper, Japan's #1 C2C marketplace (Prompt 6). FIXED Prompt 13: mercapi exposes the id as `id_` (old code read `id` → always empty → 0 results), sold status is `ITEM_STATUS_SOLD_OUT` (old check for `sold_out` never matched), Mercari Shops products use `/shops/product/{id}` URLs.
- `scrapers/reddit_scraper.py` — praw official Reddit API, searches violin subreddits (Prompt 6). Requires REDDIT_CLIENT_ID + REDDIT_CLIENT_SECRET; skips gracefully if not set.
- `scrapers/maestronet.py` — Maestronet forum classifieds, httpx + BeautifulSoup (Prompt 7).
- `scrapers/violinist_com.py` — Violinist.com forum, httpx + BeautifulSoup (Prompt 7).
- `scrapers/audiofanzine.py` — Audiofanzine classifieds, httpx + BeautifulSoup (Prompt 7).
- `ai_verifier.py` — GPT-4o-mini re-verification layer. Every listing passing keyword filters is checked by AI before Telegram send. Requires OPENAI_API_KEY; passes all through if not set (Prompt 7). Enhanced with image verification for MAYBE listings via GPT-4o-mini vision (Prompt 8).
- `price_tracker.py` — SQLite price history, deal detection (30%+ below average). Currency conversion for 10 currencies. Integrated into main.py pipeline (Prompt 8).
- `status_tracker.py` — SQLite per-scraper stats + /status JSON dashboard (Prompt 9).
- `GET /status` endpoint — comprehensive bot health info: last cycle, per-scraper stats, all-time totals, price history (Prompt 9).

### Disabled scrapers (anti-bot blocked, files retained for future re-activation)

- `scrapers/kleinanzeigen.py` — disabled (Cloudflare anti-bot). Covered by Google CSE.
- `scrapers/wallapop.py` — disabled (Datadome anti-bot). Covered by Google CSE.
- `scrapers/leboncoin.py` — disabled (anti-bot). Covered by Google CSE.
- `scrapers/maestronet.py` — disabled (404 / search errors). Covered by Google CSE.
- `scrapers/violinist_com.py` — disabled (404 / search errors). Covered by Google CSE.
- `scrapers/audiofanzine.py` — disabled (404 / search errors). Covered by Google CSE.

### What is broken / known issues post-Prompt 14
- **Google CSE API sunsets January 1, 2027** (confirmed; already closed to new customers). Brave scraper is ready (`BRAVE_API_KEY`); Google must be removed before 2027.
- **Sites blocked from EU datacenter IPs (Railway)** — verified 2026-09-07: OfferUp (403 geo), Mercari US (Cloudflare), Etsy (403), Guitar Center (TCP timeout), Facebook Marketplace (login wall), Yahoo JP web + API, Buyee, ZenMarket, Catawiki, Proxibid, Heritage, the-saleroom, Bidspotter, Lot-tissimo, Easylive, Interencheres, Auction.fr, Allegro, Ricardo, tutti.ch, Wallapop API, Vinted (Datadome), Invaluable + LiveAuctioneers + EstateSales (JS shells). Covered only via Google/Brave site groups. Setting `US_PROXY_URL` (a US residential/VPS HTTP proxy) re-enables Guitar Center and routes Facebook's Chromium through it; OfferUp/Mercari US scrapers are NOT written yet (cannot be verified without the proxy).
- **Brave, US proxy, Reddit need owner-side setup** — keys/URLs in Railway Variables; every one of these scrapers skips gracefully and is excluded from the watchdog when unconfigured.
- **Facebook Marketplace scraper (Playwright)** most likely returns 0 on Railway (login wall). Not verifiable locally (no Chromium). Check Railway logs for `Facebook Marketplace: N listings found`; if always 0, disable to save ~40 s/cycle.
- **eBay and Reddit not verifiable locally** — the local `.env` has empty values; credentials live only in Railway Variables. Confirm in Railway logs that eBay answers HTTP 200 (the bogus `X-EBAY-C-ENDUSERCTX` placeholder header was removed in Prompt 13).
- **Violas are dropped** (title word "viola" in `filters.NOISE_TITLE_RX`) per §1 scope. The Reverb "ZETA Jazz Modern Electric Viola" therefore no longer alerts. Remove "viola"/"violas" from that list if the owner wants violas.
- **Railway DB is ephemeral** — after this deploy the first cycle will alert every currently live listing (≈5 Reverb + 1 Subito) as "new".

### Database state (zeta_listings.db)
- 18 total entries, of which 3 are real Zeta violins:
  - "Zeta Strados Modern - Electric Violin" (Craigslist sfbay)
  - "ZETA Jazz Modern 4-String Electric Viola violin w/MIDI" (Reverb)
  - "Zeta Strados Electric Violin" (Reverb)
- 15 entries are noise captured by the old Subito scraper from unrelated 
  ads crawled out of __NEXT_DATA__ tree (Yamaha YEV-104, Bridge Aquila, 
  Fender FV-1, Roland, Ibanez, Rocktile, "casa di alluminio", vinyl records, 
  Sennheiser microphones). Owner decision: leave the DB as is — these 15 
  URLs will simply never re-alert, no harm done.

---

## 3. ARCHITECTURE

File layout (top level):

- main.py — Entry point + AsyncIO scheduler + HTTP server + watchdog + weekly digest
- filters.py — ALL keyword lists (§4) and filter logic (§5); word-boundary regex
- liveness.py — dead-listing detection for search-engine hits
- dedup.py — cross-platform duplicate detection
- fx.py — live exchange rates (frankfurter.app, cached)
- telegram_commands.py — /cauta /status /active via long polling
- diagnostics.py — startup reachability probe of blocked sites
- config.py — Env-var-based configuration
- database.py — SQLite dedup (zeta_listings.db)
- notifier.py — Telegram sendMessage wrapper
- tests/test_filters.py — filter regression tests (`python -m tests.test_filters`)
- scrapers/ — Per-platform scraper modules
  - __init__.py
  - base.py — Base class: BROWSER_UA, price/year/location helpers, relevance scoring
  - reverb.py — Reverb.com public API (browser UA, token optional)
  - ebay.py — eBay Browse API (OAuth2, 13 marketplaces)
  - google.py — Google Custom Search (rotating keyword × site-group matrix)
  - brave.py — Brave Search API (Google replacement; same site matrix)
  - shopify_dealers.py — Electric Violin Shop (used), StringWorks (pre-owned), Guitar Chimp via Shopify JSON
  - craigslist.py — Craigslist internal JSON API (sapi) across all US + CA areas, posting pages for descriptions
  - shopgoodwill.py — ShopGoodwill.com buyer API (US auctions)
  - hibid.py — HiBid GraphQL lotSearch (US/CA estate & liquidation auctions)
  - kijiji.py — Kijiji.ca (Apollo cache in __NEXT_DATA__)
  - marktplaats.py — Marktplaats.nl + 2dehands.be (open JSON API)
  - willhaben.py — Willhaben.at (__NEXT_DATA__ advertSummaryList)
  - schibsted.py — FINN.no, Tori.fi, DBA.dk, Blocket.se (JSON-LD Product lists)
  - gumtree.py — Gumtree UK (server-rendered tiles)
  - olx.py — OLX PL/PT/BG/UA (open JSON API)
  - subito.py — Subito.it (Italian classifieds; nationwide __NEXT_DATA__ parse)
  - kleinanzeigen.py — Kleinanzeigen.de (Playwright headless Chromium)
  - wallapop.py — Wallapop (Spain, public API)
  - leboncoin.py — Leboncoin.fr (httpx + __NEXT_DATA__)
  - mercari_jp.py — Mercari Japan (mercapi async wrapper)
  - reddit_scraper.py — Reddit (praw, asyncio.to_thread)
  - maestronet.py — Maestronet forum (httpx + BeautifulSoup)
  - violinist_com.py — Violinist.com forum (httpx + BeautifulSoup)
  - audiofanzine.py — Audiofanzine classifieds (httpx + BeautifulSoup)
- ai_verifier.py — GPT-4o-mini re-verification (httpx direct, no openai package)
- status_tracker.py — Per-scraper stats + /status dashboard (SQLite)
- price_tracker.py — Price history + deal detection (SQLite)
- requirements.txt
- railway.toml — Railway build + deploy config
- env.example — Template for env vars
- zeta_listings.db — SQLite dedup (currently committed to repo, should be 
  gitignored in future cleanup)

Execution flow per run:
1. Scheduler fires at 09:00 UTC (or manual POST /search)
2. `run_search_cycle()` builds list of scrapers, runs them concurrently 
   (semaphore = 4)
3. Each scraper returns a list of dicts `{id, platform, title, price, 
   location, url, description, relevance_score, ...}`
4. Main filter pipeline = `filters.classify()`: other-brand (title) → noise → 
   intent → sold/ended (title) → Zeta-violin acceptance (§5) → URL validity → DB dedup
5. New listings flushed to Telegram immediately per-platform (so partial 
   results are not lost on container restart)
6. Cycle summary logged; if no new listings, a "no changes" message is sent

---

## 4. MASTER KEYWORD LIST — ZETA VIOLIN

This is the ONLY authoritative list. All scrapers and filters reference it.

### 4.1 CLASS A — Strong Zeta identifiers (stand-alone)

Brand strings (case-insensitive):
- Zeta, ZETA
- Zetta (common misspelling)
- ZetaMusic, Zeta Music, Zeta Music Systems

Unique model codes (Zeta-specific — accept without brand string):
- JV44, JV45 — Jazz Vintage 4/5-string
- SV24, SV25 — Strados V2 4/5-string
- SV43 — Jazz Modern
- CV44 — Jazz Classic
- EV25, EV44 — EV Acoustic Pro

Signature artists (Zeta-only — accept without brand string):
- Jean-Luc Ponty, Jean Luc Ponty, JLP, JLP5
- Boyd Tinsley (signature Strados Modern, black)
- Eileen Ivers (signature Strados Acoustic Pro, blue)

Partial signature (requires additional Zeta or violin context):
- Vanessa-Mae, Vanessa Mae (also used other violins in her career)

### 4.2 CLASS B — Zeta model names (require Zeta OR violin context)

- Strados (alone is OK — very few other brands use this name)
- Jazz Fusion, Jazz Standard (former name), Jazz Modern, Jazz Classic, 
  Jazz Acoustic Pro
- Strados Modern, Strados Fusion, Strados Acoustic Pro, 
  Strados Standard, Strados Legacy
- E-Fusion, E-Modern, EV Acoustic Pro
- Acoustic Pro (requires Zeta in context — generic term)

### 4.3 CLASS C — Violin words (multi-language context)

| Language | Keywords |
|---|---|
| EN | violin, violins, fiddle |
| IT | violino, violino elettrico |
| FR | violon, violon électrique |
| ES | violín, violín eléctrico |
| DE | Geige, elektrische Geige |
| NL | viool, violijn, elektrische viool |
| PL | skrzypce, skrzypce elektryczne |
| PT | violino |
| JP | バイオリン, ヴァイオリン, electric violin |

### 4.4 Configuration variants (do NOT filter out)

- 4-string, 4 string, 4-corzi
- 5-string, 5 string, 5-corzi
- 6-string (rare custom)
- fretted, with frets
- MIDI, MIDI violin
- legacy, prototype, custom

### 4.5 BLACKLIST — Noise (drop immediately if matched)

Non-violin Zeta-brand products:
- Arc'teryx, Arcteryx, jacket, jackets, hoodie, coat, shell, 
  hardshell, backpack, pants, ski, snowboard
- Zeta phi beta (US sorority)
- Zeta reticuli (astronomy)
- Zeta cartridge, Zeta pump, Zeta potential

Non-purchase intent:
- WTB, wanted to buy, looking for, in search of, ISO
- part only, parts only, for parts, repair, broken, defect, not working
- case only, bow only, bridge only, pickup only, gig bag only, cover only

Other electric violin brands that are NOT Zeta:
- Yamaha, Silent violin, YEV, YEV-104, YEV-105, SV-200, SV-250, EV-205 
  (note: SV-200 series is Yamaha, distinct from Zeta SV24/SV25)
- Bridge violin, Bridge Aquila, Bridge Draco, Bridge Lyra, Bridge Golden Tasman
- NS Design, NS WAV, NS CR
- Wood violin, Mark Wood, Wood Viper, Stingray
- Fender FV-1, Fender electric violin
- Stagg, Cantini, Cecilio, Kinglos, Glasser, ECO-ION
- Electric Violin Lutherie, EVL

### 4.6 EXCLUDED LOCATIONS (owner preference)

- Country "Romania" / ISO code "RO" (match only full word/code, not substring)

---

## 5. FILTER LOGIC (pseudo-code)

    def is_valid_zeta_violin(title, description, platform):
        text = (title + " " + description + " " + platform).lower()

        # DROP: noise blacklist
        if any(term in text for term in NOISE_BLACKLIST):
            return False

        # DROP: non-purchase intent
        if any(term in text for term in EXCLUDE_INTENT):
            return False

        # DROP: other electric violin brands
        if any(brand in text for brand in OTHER_VIOLIN_BRANDS):
            return False

        # ACCEPT: unique Zeta model code stand-alone
        if any(code in text for code in UNIQUE_MODEL_CODES):
            return True

        # ACCEPT: unique Zeta signature artist
        if any(artist in text for artist in ZETA_ONLY_ARTISTS):
            return True

        # ACCEPT: Zeta brand + violin context
        has_zeta = "zeta" in text or "zetta" in text
        has_violin = any(v in text for v in VIOLIN_TERMS_MULTILANG)
        has_model = any(m in text for m in ZETA_MODEL_NAMES)
        if has_zeta and (has_violin or has_model):
            return True

        return False

---

## 6. CODING CONVENTIONS (Python)

- Python 3.11+ (Railway runtime)
- async/await everywhere I/O happens; use httpx.AsyncClient (not requests)
- Type hints on every function signature
- logging module, never print(). Log levels: INFO for normal flow, 
  WARNING for non-fatal issues, ERROR for failures
- Every scraper subclasses BaseScraper from scrapers/base.py
- Every scraper returns a list of dicts with REQUIRED keys: id, platform, 
  title, price, location, url, description, relevance_score
- NO per-scraper state in instance variables between runs. Each .search() 
  call is independent.
- Environment variables loaded via os.getenv() in config.py. Never 
  os.environ[...] without a default — container must start even with 
  missing optional vars.
- NO print(), NO "except: pass" (always log the exception), NO hardcoded 
  secrets
- Timeouts on EVERY network call (default 15s, max 30s)
- Retries via main.py orchestrator, NOT per-scraper (avoid double retries)
- HTTP status codes: check resp.status_code before resp.json() / resp.text
- Use follow_redirects=True for sites that redirect (Subito, Allegro)
- User-Agent: set a realistic browser UA for scrape targets, or 
  "ZetaViolinHunter/1.0" for sites where identifying ourselves is OK

---

## 7. ANTI-PATTERNS (NEVER DO)

- Don't use requests (sync) — always httpx.AsyncClient
- Don't swallow exceptions silently — always log
- Don't add new scrapers that return dummy/empty results — delete the file 
  instead
- Don't log the full response body — truncate to 300 chars
- Don't commit zeta_listings.db changes to git (it's runtime state)
- Don't commit .env files
- Don't hardcode API keys, tokens, or URLs with credentials
- Don't make blocking calls in async functions (use asyncio.to_thread if 
  needed)
- Don't use time.sleep() in async code — use asyncio.sleep()
- Don't iterate __NEXT_DATA__ trees blindly — extract only the specific 
  listing nodes to avoid capturing unrelated recommended ads
- Don't use substring match for country codes — match exact tokens
- Don't increment Google Custom Search quota without a daily guard
- Don't re-run a scrape cycle on container restart (wastes quota) — add a 
  "last_run" DB guard before running on startup
- Don't push breaking changes without testing via POST /search first on 
  Railway

---

## 8. DEPLOYMENT (Railway.app)

Build system: railway.toml declares builder = "railpack". Railway 
auto-installs from requirements.txt.

Start command: python main.py (via railway.toml [deploy] startCommand).

Restart policy: always (container restarts on crash).

Port: Railway auto-assigns PORT env var — main.py currently hardcodes 
8080. This works for internal health checks but does NOT give a public URL. 
Manual /search triggering is done via "railway run curl -X POST 
http://localhost:8080/search" from a local Railway shell, or by temporarily 
exposing port 8080 in Railway settings.

Logs: Railway dashboard → Deployments → Logs. Python logging writes to 
stderr which Railway labels as [error] tag (cosmetic — not actual errors).

Persistent storage: zeta_listings.db is on ephemeral container filesystem. 
For production, a Railway volume mount would be needed — currently acceptable 
because dedup is rebuilt naturally from Telegram history + short memory.

---

## 9. ENVIRONMENT VARIABLES

### Build-time (set automatically by nixpacks.toml — do NOT configure in Railway Variables)

- `PLAYWRIGHT_BROWSERS_PATH` — Playwright sets this during `playwright install`;
  browser binaries land in the virtualenv. No manual action needed.

### New in Prompt 1b (no new required vars — these are SDK keys used starting Prompt 2 and Prompt 9)

- EBAY_CLIENT_ID (optional until Prompt 2)
- EBAY_CLIENT_SECRET (optional until Prompt 2)
- ANTHROPIC_API_KEY (optional until Prompt 9)
- REDDIT_CLIENT_ID (optional until Prompt 8)
- REDDIT_CLIENT_SECRET (optional until Prompt 8)
- REDDIT_USER_AGENT (optional until Prompt 8)

Names only — values live in Railway Variables tab, never committed.

Required:
- TELEGRAM_BOT_TOKEN — from @BotFather
- TELEGRAM_CHAT_ID — from @userinfobot
- GOOGLE_API_KEY — Google Cloud Console
- GOOGLE_CSE_ID — programmablesearchengine.google.com

Required after eBay migration (REQUIRED — configured):
- EBAY_CLIENT_ID — developer.ebay.com (formerly EBAY_APP_ID)
- EBAY_CLIENT_SECRET — developer.ebay.com Cert ID

Optional tuning:
- SEARCH_HOURS (default "12" — hours in SEARCH_TIMEZONE; legacy SEARCH_HOUR is IGNORED since Prompt 14)
- SEARCH_TIMEZONE (default "Europe/Bucharest" — one run per day at 12:00 Romania time, DST-safe)
- Google/Brave per-run budgets default to 96 and 32 divided by the number of runs per day; guards default to 20h with one run/day
- MIN_PRICE (default 0)
- MAX_PRICE (default 99999)
- CONDITION (default "used" = second-hand only, drops New/Brand New/Open box/B-Stock + dealers + shop language; "all" = no filter — tried for one run on 2026-09-10, owner rejected it: every alert was new dealer stock)
- EXCLUDED_SELLERS (default "electricviolinshop,electric violin shop,zetaviolins,zeta violins,zetamusic.com" — new-stock Zeta dealers, matched against seller/shop/URL host)
- MIN_YEAR (default 1980)
- MAX_YEAR (default = next calendar year, computed at startup — Prompt 13; a fixed 2026 would have dropped every "2027" mention from January)
- REVERB_API_TOKEN (optional — Reverb works without it with a browser UA; a token only raises rate limits)
- GOOGLE_QUERIES_PER_RUN (default 48 — 2 runs/day must stay ≤ 100)
- GOOGLE_GUARD_HOURS (default 10 — skip Google if it ran less than N hours ago)
- SCRAPER_TIMEOUT_SEC (default 900)
- SCRAPER_RETRIES (default 1)
- SCRAPER_CONCURRENCY (default 4)
- CRAIGSLIST_CONCURRENCY (default 10, clamped 4–16 — requests against sapi.craigslist.org)
- CRAIGSLIST_MAX_US_CITIES (default 0 = all areas of CRAIGSLIST_COUNTRIES)
- CRAIGSLIST_COUNTRIES (default "US,CA")

Added in Prompt 14 (all optional):
- DB_PATH (default "zeta_listings.db" — set to e.g. /data/zeta_listings.db with a Railway volume mounted at /data)
- BRAVE_API_KEY, BRAVE_QUERIES_PER_RUN (16), BRAVE_GUARD_HOURS (10)
- US_PROXY_URL (http://user:pass@host:port — US egress for Guitar Center + Facebook Marketplace)
- SEARCH_TOKEN (protects POST /search and GET /status when set), PORT (default 8080; Railway injects it)
- PRICE_DROP_PCT (15), WATCHDOG_ZERO_STREAK (3), SEND_NO_CHANGES (true), SEND_PHOTOS (true)
- WEEKLY_DIGEST_DAY (default "sun"; "" disables), STARTUP_DIAGNOSTICS (true)
- EXCLUDED_SELLERS (default "zetaviolins,zeta violins,zetamusic.com")
- GOOGLE_DAILY_QUOTA (96 — hard per-Pacific-day ledger), GOOGLE_GUARD_HOURS / BRAVE_GUARD_HOURS (10)
- STARTUP_RUN_GUARD_HOURS (6 — no cycle at container start if one started more recently)
- MIN_PRICE / MAX_PRICE are in **USD** (local prices are converted first)

---

## 10. MANUAL STEPS

### Done
- Railway project created, GitHub repo connected, auto-deploy on push to main
- Telegram bot created (@BotFather), token stored
- Telegram chat ID captured (@userinfobot)
- Google Custom Search: API key + CSE ID created, "Search entire web" enabled
- eBay developer account created, App ID issued (but Finding API now dead — 
  needs Client Secret for Browse API migration)

### Pending
- ~~Obtain eBay Client Secret (Cert ID) for OAuth2 Browse API~~ ✅ Done
- ~~Create Reverb Personal Access Token~~ — NOT needed (Prompt 13: browser UA fixes the 403; token optional)
- After deploying Prompt 13: trigger `POST /search` on Railway and check the logs for `Reverb: N listings found`, `Craigslist: … requests`, `Subito: N listings found`, eBay HTTP status, `Facebook Marketplace: N listings found`
- Optional: create Reddit API credentials (reddit.com/prefs/apps, "script" type) → REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET in Railway, enables r/Gear4Sale etc.
- **Mount a Railway volume** (e.g. at /data) and set `DB_PATH=/data/zeta_listings.db` — otherwise every deploy re-alerts all live listings and resets the Google/Brave cursors
- **Create a Brave Search API key** (api-dashboard.search.brave.com, $5 monthly credit) → `BRAVE_API_KEY`
- **Optional US proxy** (`US_PROXY_URL`) to unlock Guitar Center + Facebook Marketplace; then write OfferUp / Mercari US scrapers
- Optional: `SEARCH_TOKEN` + a public Railway domain to trigger `/search` from the phone
- Remove Google CSE before January 1, 2027 (Brave already wired in)

---

## 11. PHASES PLAN

- Prompt 0 — Create CLAUDE.md foundation (COMPLETED 2026-04-16)
- Prompt 1a — Prune dead code: remove 52 stub scrapers, Procfile, scrapy dep, duplicate 58com.py ✅ COMPLETED (2026-04-16)
- Prompt 1b — Add Playwright + praw + mercari deps + Railway Chromium install ✅ COMPLETED (2026-04-16)
- Prompt 2 — eBay Browse API migration ✅ COMPLETED (2026-04-16)
- Prompt 3 — Subito strict + Reverb tune + location fix + Google quota ✅ COMPLETED (2026-04-16)
- Prompt 4 — MERGED into Prompt 3
- Prompt 5 — European marketplaces + Dockerfile ✅ COMPLETED (2026-04-16)
- Prompt 6 — eBay dedup + Mercari JP + Reddit ✅ COMPLETED (2026-04-16)
- Prompt 7 — Music forums (Maestronet, Violinist.com, Audiofanzine) + AI re-verification (GPT-4o-mini) ✅ COMPLETED (2026-04-16)
- Prompt 8 — Price history + image verification + deal detection ✅ COMPLETED (2026-04-16)
- Prompt 9 (FINAL) — Dashboard /status + disable blocked scrapers + per-scraper stats ✅ COMPLETED (2026-04-16)

- Prompt 10 — Reverb +3 keywords, 2x/day schedule (09:00+21:00 UTC), Google 10h guard ✅ COMPLETED (2026-04-16)
- Prompt 11 — Deep audit + zero-results root cause fixes ✅ COMPLETED (2026-05-27)
- Prompt 12 — Craigslist rewrite (JSON-LD + 2023 HTML selectors) + Yahoo Auctions JP + Guitar Center Used + Facebook Marketplace (Playwright) ✅ COMPLETED (2026-05-27)
- Prompt 13 — Live-probe audit + fixes: Reverb UA, Craigslist sapi rewrite (all US+CA areas), Subito originalList, filters.py word-boundary rewrite + tests, Google CSE rotating matrix with US/auction/forum groups, ShopGoodwill scraper, Mercari id_/sold fixes, Yahoo JP deleted, MAX_YEAR dynamic, .env untracked ✅ COMPLETED (2026-09-07)
- Prompt 16 — Full audit (own + independent Opus review): title-first noise/intent, USD price range, mark-seen-after-delivery, liveness cache + concurrency, try/finally cycle, misfire grace, startup guard, Google quota ledger, dedup annotate-only, eBay newest+paging, WAL, Yahoo JP scraper, dead code removed ✅ COMPLETED (2026-09-10)
- Prompt 15 — "Nothing must slip": description-level recall (Craigslist bodies, eBay EXTENDED, category-scoped bare-brand queries), 6 more eBay marketplaces, ships-to-Romania flag, Shopify dealer trade-ins, Telegram commands, cross-platform dedup, live FX + EUR in alerts, weekly digest, startup reachability diagnostic, JP/Cyrillic search queries, second-hand-only rule, liveness check for search-engine hits, once-a-day schedule at 12:00 Bucharest ✅ COMPLETED (2026-09-07)
- Prompt 14 — Reliability + coverage: watchdog, price-drop alerts, Telegram photos, DB_PATH volume, Craigslist descriptions, Reverb make=Zeta, Brave Search, US proxy plumbing, SEARCH_TOKEN/PORT, GitHub Actions tests; 8 new direct scrapers (HiBid, Kijiji, Marktplaats/2dehands, Willhaben, FINN/Tori/DBA/Blocket, Gumtree UK, OLX ×4); multilingual WTB + violin terms; EU price parsing ✅ COMPLETED (2026-09-07)

Bot is operational. See Section 2 "What is broken" for remaining known issues.

---

## 12. DECISIONS LOG

| Date | Decision | Justification |
|---|---|---|
| 2026-10-05 | Connect the existing Apify tasks through the bot's scheduler with persistent reservations and two-stage filtering | Owner requested API integration after a free pilot found actual Zeta listings; broad Facebook recommendations and partial failures require validation before notifications. Free credit must not become uncontrolled recurring spend. |
| 2026-09-07 | **One search per day at 12:00 Europe/Bucharest** (`SEARCH_HOURS=12`, `SEARCH_TIMEZONE`), Google 96 queries/run, Brave 32/run, guards 20h | Owner request. Scheduler timezone is Bucharest so the hour survives DST; budgets scale automatically if more hours are added. Startup run on deploy still happens (guards protect quotas). |
| 2026-09-07 | **Search-engine hits are verified before alerting** (`liveness.py`): (1) hits on hosts we scrape directly (Reverb, eBay, Craigslist, Subito, Marktplaats, Kijiji, Willhaben, HiBid, ShopGoodwill, OLX, Nordics, Gumtree, Mercari JP) are dropped — those sites are removed from the Google/Brave site groups too; (2) every other new hit is fetched once: 404/410, redirect to home/search, or a multilingual "listing has ended / posting expired / non più disponibile" marker = dead → marked seen, never alerted; Reverb URLs are checked via the API `state`; (3) matrix queries limited to the past year (`dateRestrict=y1`, `freshness=py`). Max 30 checks per scraper per cycle; network errors keep the listing | Owner received Brave/Google alerts for Reverb/eBay pages ended in 2008–2013. Direct scrapers only return live inventory, so search engines are useful only for sites we cannot reach, and only after a liveness check. |
| 2026-10-05 | Shared bounded keyword rotation, 10:00/22:00 local schedule, direct GovDeals/AllSurplus and auction groups prioritised by verified past Zeta sales | Owner requests worldwide model-based discovery and auctions beyond GovDeals, within $5 Railway budget; no new paid service. |
| 2026-10-05 | Disable text-year filtering by default, allow explicit violin-containing mixed lots, verify sale evidence, durable delivery queue and comparable asking prices | Production MAX_YEAR=2014 still excluded modern date mentions; GovDeals mixed lot was wrongly rejected for viola. HTTP 200 and a global price average were unreliable evidence. |
| 2026-09-10 | **Condition filter back ON by default** (`CONDITION=used`) after a one-run trial with `all` | Owner tried `all` ("elimină, să văd ce o să fie după") and rejected it the same day: "îmi tot dă viori modele noi". Second-hand only is the settled rule; new signature models from dealers are NOT wanted. |
| 2026-09-07 | **Second-hand only, any model/year** (`CONDITION=used` default): drop platform conditions New/Brand New/Open box/B-Stock, new-stock dealers (`EXCLUDED_SELLERS`: electricviolinshop, zetaviolins, …) and shop language in titles (brand new, NIB, authorized dealer, in stock). MIN_YEAR/MAX_YEAR kept only as a loose text guard | Owner: "modele noi sunt OK dacă sunt second-hand, nu nou-nouțe". The text year filter cannot tell manufacture year (sellers write purchase years), so MAX_YEAR=2014 would again drop vintage listings; condition + seller are the reliable signals. Verified live: the 2 Electric Violin Shop "Brand New" Zetas are dropped, the 3 used ones pass. |
| 2026-09-07 | Prompt 14: watchdog on `fetched` (pre-filter count) instead of on filtered results | Broad-query scrapers (Craigslist, ShopGoodwill, HiBid, OLX) legitimately return 0 Zeta candidates most cycles; only "source returned nothing" is a failure signal. Unconfigured scrapers (`is_configured()` False) are excluded. |
| 2026-09-07 | Prompt 14: direct scrapers only for sites that answered a live probe from an EU IP (HiBid GraphQL, Kijiji, Marktplaats/2dehands, Willhaben, FINN/Tori/DBA/Blocket, Gumtree UK, OLX). Catawiki, Proxibid, Heritage, the-saleroom, Bidspotter, Lot-tissimo, Easylive, Interencheres, Buyee, ZenMarket, Allegro, Ricardo, tutti.ch, Vinted, Invaluable, LiveAuctioneers, EstateSales left to Google/Brave | §7: no scrapers that return empty results. Probe table in this row is the authoritative list of what a Railway (EU) container can and cannot reach as of 2026-09-07. |
| 2026-09-07 | Prompt 14: US proxy as env plumbing only (`US_PROXY_URL`), no OfferUp/Mercari US scrapers yet | Cannot verify blind scrapers without a US egress; Guitar Center (existing, verified selectors) and Facebook Chromium are wired to the proxy. |
| 2026-09-07 | Prompt 14: photos via `sendPhoto` with 1000-char caption, fallback to text | Owner sees the instrument without opening the link; Telegram caption limit is 1024. |
| 2026-09-07 | Prompt 14: price-drop threshold 15%, stored per listing in `last_prices` | Reverb/eBay/Craigslist re-list the same item with new prices; a 15% cut on a known Zeta is actionable, smaller moves are noise. |
| 2026-09-07 | Reverb: browser User-Agent instead of `ZetaViolinHunter/1.0`; token optional | Live probe: 403 (HTML) with bot UA, 200 without any token with a Chrome UA. The Prompt 11 "needs token" diagnosis was wrong; owner never had to create a token. |
| 2026-09-07 | Craigslist rewritten on `sapi.craigslist.org` JSON API + `reference.craigslist.org/Areas`; 3 broad queries per area instead of 8 keywords × 2 categories | RSS 403, geo index dead, HTML JS-rendered, JSON-LD without URLs → old scraper returned 0. sapi: 1404 requests / 28 s / all 200. Broad "zeta"+"strados" queries + local signal filter catch titles like "Zeta Strados 5-string" that narrow queries missed. |
| 2026-09-07 | Subito: parse `originalList`/`galleryList`, nationwide query without city, DuckDuckGo fallback removed | `.items.list` is always empty; "Zeta violino Milan" returned 0 while "Zeta violino" returned 2 (incl. a real Acoustic Pro). Fallback produced stale search-engine results. |
| 2026-09-07 | New `filters.py` with word-boundary regex; substring lists in main.py/config.py removed | Substring matches dropped legit listings: "hard shell case"→shell, "clear coat"→coat, "skilled"→ski, "sold as is"→SOLD, "recommended"→ENDED, "no defects"→defect, "repaired"→repair, "unwanted gift"→wanted, "if you're looking for"→looking for. Also implements §4.1/§4.2 acceptance without brand string, §4.5 other-brand blacklist (title only), JP/NL terms, replica and accessory blacklists (AI verifier is gone, so noise must be caught here). |
| 2026-09-07 | Violas dropped (title word "viola") | §1 scope says violins only. Flip by removing "viola"/"violas" from `NOISE_TITLE_RX`. |
| 2026-09-07 | Google CSE: 48 queries/run, rotating keyword × site-group matrix with cursor, 6 fresh global queries with `dateRestrict=w2`, 12 site groups incl. US/auctions/forums; mark run on 429 | 65 × 2 runs = 130 > 100/day (quota resets at midnight Pacific, both runs same day) → evening run truncated. Same 10 relevance-ranked results every run → 0 new. US retail/auction/forum groups were never queried. |
| 2026-09-07 | New ShopGoodwill scraper (buyer API) | Verified reachable from EU IP without auth; US-wide donated instruments; description search. |
| 2026-09-07 | Yahoo JP scraper deleted | API answers 403, web blocks EEA, no app id ever configured → permanently 0. Google CSE `site:auctions.yahoo.co.jp` covers it. Per §7: no scrapers that return empty results. |
| 2026-09-07 | Mercari JP: read `id_`, match "sold" in status, Shops URLs | mercapi field is `id_`; old code read `id` → every item skipped → scraper always returned 0. Status strings are `ITEM_STATUS_SOLD_OUT`. |
| 2026-09-07 | MAX_YEAR default = next calendar year; eBay `X-EBAY-C-ENDUSERCTX` placeholder header removed; `.env` untracked from git; `SEARCH_HOURS` env | Fixed 2026 would drop every "2027" mention from Jan 1. Header contained literal `<ePNCampaignId>`. `.env` was tracked despite `.gitignore` (values were empty). Scheduler ignored SEARCH_HOUR. |
| 2026-04-16 | Added price history (SQLite), deal detection (30% below avg), image verification (GPT-4o-mini vision), enhanced Telegram alerts | Prompt 8. Cost ~$0.001/listing text + ~$0.003/listing image. |
| 2026-04-16 | Added Maestronet, Violinist.com, Audiofanzine forum scrapers + GPT-4o-mini AI re-verification layer | Prompt 7. Forums catch niche listings missed by marketplaces. AI rejects false positives (jackets, accessories, wrong brand) before Telegram send. Fail-open: OPENAI_API_KEY absent or API error → listing passes through. Used httpx directly, no openai pip package. |
| 2026-04-16 | Fixed eBay duplicates (dedup on itemId not URL), added Mercari JP (mercapi), Reddit (praw) | Prompt 6. eBay same item had different URLs per marketplace. Mercari uses async API wrapper. Reddit uses praw in asyncio.to_thread. |
| 2026-04-16 | Fixed Kleinanzeigen (BS4 fallback selectors), Wallapop (Origin/Referer headers + web fallback), Leboncoin (switched to Playwright) | Prompt 5-fix. All 3 had anti-bot issues on first deploy. |
| 2026-04-16 | Added Kleinanzeigen (Playwright), Wallapop (API), Leboncoin (__NEXT_DATA__). Switched to Dockerfile with Playwright base image. Skipped Facebook Marketplace Playwright (requires login, ban risk) — covered by Google CSE. | Prompt 5 |
| 2026-04-16 | Fixed Subito noise, Reverb over-querying, location "ro" bug, Google quota waste | Prompt 3. Subito requires zeta_signals in ad text. Reverb reduced to 8kw×2pg. Location uses word-boundary match. Google guards with 20h cooldown in SQLite. |
| 2026-04-16 | Rewrote eBay scraper: Finding API → Browse API with OAuth2 | Prompt 2. 13 marketplaces, 8 keywords, client_credentials grant, 50 results per query, token cached with 30min early refresh |
| 2026-04-16 | Added 5 new Python deps + Chromium via nixpacks.toml + .gitignore | Prompt 1b. Playwright for anti-bot sites; praw/mercari for official API access; tenacity for retries; anthropic for AI re-verification in Prompt 9. Build time increases 5-10 min for Chromium download. |
| 2026-04-16 | Deleted 52 dead scrapers, Procfile, and scrapy dep; active scraper count 55 → 5 | Completed as Prompt 1a. Future marketplace coverage will be rebuilt in Prompts 5-8 using Playwright + official libraries (praw, mercari, ebay-oauth-python-client). |
| 2026-04-16 | Drop ~50 non-working scrapers rather than fix each | Net savings: fewer false positives, simpler maintenance, rely on Google Custom Search for platforms we can't scrape directly |
| 2026-04-16 | Migrate eBay to Browse API (OAuth2) | Finding API decommissioned 2025-02-05, no alternative |
| 2026-04-16 | Leave 15 junk DB entries in place | They simply dedupe by URL hash — harmless, no re-alert risk |
| 2026-04-16 | Exclude Romania from search | Owner preference (Vlad is in Romania, not buying local) |
| 2026-04-16 | Include signature artists (JLP, Boyd Tinsley, Eileen Ivers, Vanessa-Mae) | High-signal indicators of genuine Zeta violins on second-hand market |
| 2026-04-16 | Scope = violins only (no viola, cello, bass, mandolin) | Owner preference, keeps filter tight |
| 2026-04-16 | Switched Railway builder from railpack → nixpacks; added nixpacks.toml | Required to run `playwright install --with-deps chromium` at build time; railpack has no hook for post-install browser download |
| 2026-04-16 | Install only Chromium, not Firefox/WebKit | Saves ~400MB of build disk and download time; all targeted JS-heavy sites work in Chromium |
| 2026-04-16 | Reverb +3 keywords (Strados violin, 5-string MIDI, Jean-Luc Ponty), schedule 2x/day (09:00+21:00 UTC), Google guard 20h→10h | Prompt 10. Broader Reverb coverage catches listings without "Zeta" in title. Evening run doubles detection frequency. |
| 2026-04-16 | Disabled 6 anti-bot-blocked scrapers, added /status dashboard with per-scraper stats and price history | Prompt 9 (FINAL). Disabled scrapers remain in codebase for future re-activation. Active scraper count: 7. |
| 2026-04-16 | Pin playwright==1.47.0 explicitly | Each Playwright Python release bundles specific browser versions; pinning prevents surprise breakage on Railway rebuild |
| 2026-05-27 | MAX_YEAR default changed from 2014 to 2026 (config.py) | PRIMARY cause of zero results for weeks. _year_in_range() found years like "2019"/"2022" in listing descriptions (purchase year, not manufacture year) and dropped them. Zeta stopped manufacturing ~2014 but listings appear every year. |
| 2026-05-27 | Removed year_min/year_max from Reverb API parameters (reverb.py) | Reverb uses these params to filter by instrument manufacture year. Sellers rarely fill in this field; passing year_max=2014 excluded ~90% of listings silently. |
| 2026-05-27 | Added REVERB_API_TOKEN optional header to reverb.py | Reverb API now returns 401 without authentication. Token is optional with graceful degradation + warning log. Owner must create Personal Access Token at reverb.com/account/applications (scope: public). |
| 2026-05-27 | Removed /forum from URL bad_fragments filter in main.py | Forum listing URLs (maestronet.com/forum/topic/...) and Google CSE results from forum sites were being silently dropped. Forum classifieds are valid listings. |
| 2026-05-27 | Removed relevance_score threshold filtering from all scrapers and main.py | Score filter was a secondary gate that could silently drop valid listings (e.g. non-English titles, unusual formulations). _is_strict_zeta_violin() in main.py is the real guard. Score field kept in listing dict for informational purposes only. |
| 2026-05-27 | Craigslist RSS confirmed dead since ~2020 | Craigslist removed RSS support. Scraper silently returns 0 from RSS loop, then falls back to DuckDuckGo and Google CSE. No code change needed — fallback works. |

---

## 13. KNOWN BUGS

| Bug | Severity | Status |
|---|---|---|
| __pycache__ and .pyc files accidentally tracked in git | Low | Fixed in Prompt 1b (.gitignore created, files untracked via git rm --cached) |
| eBay Finding API returns 0 (decommissioned) | High | Fixed in Prompt 2 — migrated to Browse API |
| eBay sends same listing 2-3 times (different marketplace URLs) | Medium | Fixed in Prompt 6 (dedup on itemId) |
| Facebook Marketplace scraper is a stub with 402 log-spam lines | Medium | Fixed (deleted) in Prompt 1a |
| 40+ scrapers have broken CSS selectors / anti-bot blocks | Medium | Fixed (deleted) in Prompt 1a |
| "ro" in "Rome" substring match excludes legit Italian/Canadian listings | Medium | Fixed in Prompt 3 |
| Procfile says "worker" but main.py serves HTTP on 8080 | Low | Fixed (deleted Procfile) in Prompt 1a |
| scrapy in requirements.txt but not imported | Low | Fixed in Prompt 1a |
| Reverb 30 keywords × 5 pages = 150+ API calls per cycle | Low | Fixed in Prompt 3 (8×2) |
| Google CSE quota (100/day) consumed per run, wasted on restarts | Low | Fixed in Prompt 3 (20h guard) |
| Duplicate file scrapers/58com.py and scrapers/com_58.py | Low | Fixed (both deleted) in Prompt 1a |
| Kleinanzeigen/Wallapop/Leboncoin permanently blocked by anti-bot | Medium | Disabled in Prompt 9, covered by Google CSE |
| Maestronet/Violinist.com/Audiofanzine 404 on search URLs | Low | Disabled in Prompt 9, covered by Google CSE |
| MAX_YEAR=2014 caused ALL listings with modern years in description to be silently dropped | Critical | Fixed in Prompt 11 (changed default to 2026) |
| Reverb API returns 401 without auth token — scraper returned 0 results silently | High | Fixed in Prompt 11 (REVERB_API_TOKEN support + warning log). Owner must set token in Railway. |
| Reverb API year_min/year_max params silently excluded unlabeled listings | Medium | Fixed in Prompt 11 (params removed) |
| /forum in URL bad_fragments dropped maestronet.com/forum/* and similar Google CSE results | Medium | Fixed in Prompt 11 (removed from filter) |
| Craigslist RSS feed returns 0 (removed by Craigslist ~2020) | Medium | Superseded — Prompt 13 rewrote Craigslist on the sapi JSON API |
| Reverb returned 403 for bot User-Agent → 0 results for months (misdiagnosed as missing token in Prompt 11) | Critical | Fixed in Prompt 13 (browser UA) |
| Craigslist scraper returned 0 everywhere (geo index dead, JSON-LD items lack URL, HTML JS-rendered) | Critical | Fixed in Prompt 13 (sapi API, 468 areas) |
| Subito scraper parsed 0 ads (`items.list` empty; city appended to query) | High | Fixed in Prompt 13 (`originalList`, nationwide) |
| Substring filters dropped legit listings ("hard shell case", "sold as is", "no defects", "recommended", ...) | High | Fixed in Prompt 13 (`filters.py`, word boundaries, 46 tests) |
| Strict filter required literal "zeta" — dropped Strados/JV44/JLP-only, Japanese-only and Dutch titles | Medium | Fixed in Prompt 13 |
| Google CSE: 130 queries/day > 100 quota; no date restriction → same stale top-10; US groups never queried; 429 skipped the guard | High | Fixed in Prompt 13 |
| Mercari JP always 0 (read `id` instead of `id_`; sold check never matched) | Medium | Fixed in Prompt 13 |
| MAX_YEAR fixed at 2026 → time bomb on 2027-01-01 | Medium | Fixed in Prompt 13 (dynamic) |
| Yahoo JP API 403 / EEA-blocked, never configured | Low | Scraper deleted in Prompt 13; covered by Google CSE |
| `.env` tracked in git despite `.gitignore` | Low | Fixed in Prompt 13 (`git rm --cached`) |
| No alert when a scraper silently returns 0 for weeks | High | Fixed in Prompt 14 (watchdog) |
| EU price strings ("€ 6.900") parsed as 6.9 | Medium | Fixed in Prompt 14 (`parse_amount`) |
| Dutch/German/Italian "wanted" ads ("Gezocht:", "Suche") alerted as listings | Low | Fixed in Prompt 14 (multilingual INTENT_TITLE_RX) |
| Ephemeral DB re-alerts everything on each deploy | Medium | Code ready in Prompt 14 (`DB_PATH`); owner must mount a Railway volume |

---

## 14. HOW TO WORK ON THIS REPO

At the start of every coding session:
1. Read this entire CLAUDE.md file
2. Read the specific prompt given to you
3. Confirm understanding by restating the task in your own words
4. Ask the owner for clarification if anything is ambiguous — DO NOT guess
5. Make the requested changes, nothing more
6. Verify per the VERIFY section of the prompt
7. Update this CLAUDE.md file at the end of every task:
   - Move completed items from "Known Bugs" / "Pending" to "Done"
   - Add an entry to the Decisions Log if a non-obvious choice was made
   - Update "Current State" section if architecture changed

Every prompt ends with: "Update CLAUDE.md with what was built."

---

## 15. TECHNICAL STACK (updated 2026-04-16)

### Runtime

- Python 3.11
- Railway Hobby plan ($5/month, 8GB RAM)
- nixpacks builder (via nixpacks.toml)

### Core libraries (all used)

- httpx 0.27 — async HTTP client (all scrapers)
- beautifulsoup4 4.12 — HTML parsing
- lxml 5.2 — fast XML/HTML parser backend
- apscheduler 3.10 — async daily scheduler
- aiohttp 3.9 — async web server for /search, /health
- python-dotenv 1.0 — .env file loading (dev only)

### Marketplace libraries (added in Prompt 1b, used starting Prompt 5+)

- playwright 1.47 + Chromium — headless browser for FB Marketplace,
  Kleinanzeigen, Leboncoin, Wallapop
- praw 7.7 — official Reddit API
- mercapi 0.3+ — Mercari JP async API wrapper (replaces archived mercari package)
- tenacity 8.5 — retry with exponential backoff
- anthropic 0.39 — Claude Haiku SDK (Prompt 9: AI re-verification)

### Data & verification (added Prompt 8)

- price_tracker.py — SQLite price_history table, currency conversion (10 currencies), deal detection (30%+ below average)

### Infrastructure files

- requirements.txt — pip dependencies
- Dockerfile — based on mcr.microsoft.com/playwright/python:v1.47.0-noble
  (Chromium pre-installed, replaces nixpacks.toml — deleted in Prompt 5)
- railway.toml — Railway deploy config (start command, restart policy)
- .gitignore — standard Python + project-specific ignores
- CLAUDE.md — this file, single source of truth

### Why these choices

- playwright over selenium: Playwright is faster, better async
  support, modern API, better stealth out-of-the-box.
- praw over aiohttp+manual OAuth: official, maintained, handles
  rate limits natively.
- mercari over custom scraping: the package simulates Mercari JP's
  signed API requests — much more robust than HTML scraping.
- tenacity over manual retry: de-facto Python retry library; clean
  decorator syntax, exponential backoff built-in.
- anthropic over openai: we're using Claude (Haiku) for re-verif;
  using Anthropic's own SDK avoids reverse engineering.
