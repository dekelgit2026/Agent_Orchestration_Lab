---
name: deal-hunting
description: Procedure for finding evidence-backed offers in Israel for each candidate model.
---
Allowed: price_cache (DB), zap_compare, retailer_search (ksp, ivory, bug, wallashops, payngo, lastprice).
Tier 2 web (only after Zap and retailers both failed): zap.co.il, wallashops.co.il, ksp.co.il, ivory.co.il, bug.co.il,
payngo.co.il, lastprice.co.il, shekem-electric.co.il. Never Amazon / AliExpress / eBay (manual links only).
1. price_cache(model). A fresh in-stock Zap offer, or fresh offers from 2+ sites -> done for that model.
2. zap_compare(model). If fewer than 2 in-stock offers -> retailer_search on 1-2 likely retailers.
3. Per model: best offer = lowest landed_total among in-stock offers; keep up to 3 others.
4. Mark importer (official/parallel), warranty, delivery days. Unknown stays unknown.
