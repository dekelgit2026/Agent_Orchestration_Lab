---
name: deal-hunting
description: Procedure for finding evidence-backed offers in Israel for each candidate model.
---
Allowed: price_cache (DB), zap_compare, retailer_search (ksp, ivory, bug, wallashops, payngo, lastprice).
Tier 2 web (research mode, or after Zap and retailers both failed): zap.co.il, wallashops.co.il, ksp.co.il, ivory.co.il,
bug.co.il, payngo.co.il, lastprice.co.il, shekem-electric.co.il. Never Amazon / AliExpress / eBay (manual links only).
1. price_cache(model). A fresh in-stock Zap offer, or fresh offers from 2+ sites -> done for that model.
2. zap_compare(model). If fewer than 2 in-stock offers -> retailer_search on 1-2 likely retailers.
3. Per offer copy: price, shipping (number, 0 only if free is stated, else "unknown"), stock, delivery, warranty, importer,
   url, retrieved_at, evidence (= evidence_hint). Code computes landed_total and picks the best offer.
4. Research mode: for each named finalist, one search on an approved retailer; read a page only if it shows price and
   stock. Record what you could not confirm in "unknowns".
