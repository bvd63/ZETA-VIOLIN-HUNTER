# Photo discovery for second-hand electric violins

The ordinary collector, text identity and notification routes continue to run independently. Reverb's incremental native search runs at minutes 00, 15, 30 and 45 when the core search lock and schedule allow it. Its hourly check revisits three previously closed primary API IDs, rotating oldest checks first. A bound primary closed-to-live transition creates one notification event eligible for redelivery after an earlier alert.

Every 10 minutes a supplementary job attempts one native collector and one public index target using its own cursors. The native rotation includes Reverb, Leboncoin, Kijiji, Marktplaats, Subito, Schibsted, Mercari Japan, OLX and eBay. The web lane rotates the configured marketplace and auction domains with local-language terms. One in five slots targets a geographic Facebook Marketplace search, with the existing US/Canada-weighted country rotation. These are public index searches. Original Facebook Actor cards also feed the visual queue. Only Marketplace item URLs qualify on Facebook. Unverified index queries enter a retry queue. If DuckDuckGo or Serper is unavailable, Tavily may use up to two spare Basic credits per day and eight per rolling month, after reserving the complete existing schedule. Providers can refuse or lack indexed inventory. See the private status fields under `visual_search` for actual attempts and responses.

Every two minutes a separate worker claims up to four candidates. It inspects up to six new photos per offer per pass and continues longer seller galleries in later passes, retaining up to 36 attributed images. SQLite caches image vectors for seven days and failed image reads for two hours. The application stores derived vectors and reference IDs. It does not host seller photos. Reverb API and other native galleries, matched structured products and item-bound Open Graph metadata supply photos. Search thumbnails, recommendations and snippets cannot identify the photographed instrument.

The quantized DINOv2-S/14 image encoder runs locally on CPU. The model input consists of pixels. It compares angles to reference instruments and confusable controls, including acoustic violins, other electric brands, standalone hardware, violas and cases. A second pass can crop uniform studio backgrounds. Two crops of the same view do not count as two observations. The family label is tentative and the bridge cue abstains unless multiple reference instruments agree. A live offer that resembles a reference instrument is saved in SQLite under `visual:review`, with its item URL, matched photo and tentative family. Similarity alone cannot send Telegram, Pushover or price-drop alerts. The discovery worker revisits candidates and can promote an offer when its primary details identify a Zeta instrument, including by model when the title omits the brand. The private status exposes the number of saved photo leads.

The owner can list saved photo leads with `/poze`. It returns item links, never an alert, and leaves out offers that were delivered, closed, marked by the owner, or since identified by text.

A leave-one-listing-out check on the 23 Zeta and 14 control listings in the reference gallery (December 22) recovered 5 Zeta listings with the main gallery and 6 with the focused one, with 2 false control matches each. Ranking by similarity separated the groups weakly (AUC 0.59 to 0.67). The similarity score is not strong enough for alerts.

## Reproducing the blind check

From the repository root, set `ZETA_VISUAL_MODEL` to the ONNX file pinned by SHA-256 in the Dockerfile. The manifest assigns entire seller listings to the reference or evaluation side. The held-back inputs omit title, description, brand and model. The evaluation masks detected writing in the seller photos, with additional manual masks on the two requested examples. Very small unrecognized marks can remain.

```sh
PYTHONPATH=. python ops/visual_benchmark.py outputs/visual-validation --download
PYTHONPATH=. python ops/visual_delivery_replay.py outputs/visual-validation
python -m tests.test_visual_search
```

The benchmark uses 79 reference photos from 37 listings. On the 106 masked evaluation photos from 30 other listings, it surfaced 10 of 17 Zeta instruments and none of 13 controls. The JV-204, JV5, a Jean-Luc Ponty Signature, two other Jazz variants and several Strados were among the hits. It abstained on seven instruments. Some thresholds were informed by development examples. These counts describe this set and do not estimate recall across all marketplaces.

The offline delivery replay uses opaque item IDs, the title “Violon électrique”, masked seller photos, primary API fixtures, a temporary database and a simulated Telegram transport. It covers the two requested examples, JLP, Strados, an acoustic violin, a separate pickup and a sold listing. The replay checks that matching unidentified instruments can be retained without sending any phone alert.

The photo manifest uses public listing IDs at [Reverb](https://reverb.com). Model provenance is recorded in the [pinned ONNX model repository](https://huggingface.co/Xenova/dinov2-small/tree/c2bb04a51fab207c420665f1946016107bffc701).
