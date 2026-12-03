---
name: hotel-search
description: Procedure for searching hotels from approved sources for a private traveler.
---
Allowed sources (architect decision, agent may not add):
1. Expedia connector (search_hotels)
2. eDreams connector (search_hotels)
3. Tier 2 web fallback (ONLY after both connectors failed): hotels.com, expedia.com, agoda.com, trip.com, kayak.com, tripadvisor.com, google.com (Hotels), hostelworld.com, marriott.com, hilton.com, accor.com. NOT Booking.com.
   Web prices: evidence "live" (date-specific) or "estimate" ('from'/indicative), cite source URL, total stay incl. taxes if shown (else say so); status at most "partial". List kept in app/tools.py (WEB_SOURCES).

Loop
1. Check inputs: destination/area, check-in, check-out, guests, hotel budget (total), must-haves.
2. Search tier 1 (both connectors). Collect options.
3. Drop options over budget, wrong dates, wrong guests. Record each drop in rejected with the reason.
4. If fewer than 3 valid options and area is flexible, widen area once. Never widen dates.
5. If connectors fail twice or return nothing, use browser fallback (max 3 pages, text only).
6. If two sources disagree on price for the same hotel, keep both and flag it.
7. Rank by price fit, then rating, then free cancellation. A hotel with NO rating ranks below every rated hotel within budget (red flag). Return top 3-5, each with a one-line "why". Stop.
Airbnb and Booking.com are never searched (terms prohibit automated access); the orchestrator offers Airbnb as a manual link.

## V2 search loop (lean and wide)
1. Write the source plan (first actions_taken line). 2. Search the planned sources (connectors first).
3. Apply the hard constraints; record every rejection with its reason (and total when it is a price rejection).
4. Cross-check the top candidate on a second source when the budget allows; keep both prices if they differ.
5. Stop at 1-3 qualifying options with the top cross-checked, or when a web budget is spent; say which.
Wide mode: Mission.web lists your own budget, max sources and the approved domains - use nothing else.
