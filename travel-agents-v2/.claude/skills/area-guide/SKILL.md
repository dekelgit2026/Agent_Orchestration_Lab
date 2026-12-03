---
name: area-guide
description: Procedure for describing what is near a chosen hotel, tailored to the trip's purpose, with evidence.
---
Allowed sources: search_nearby (lab fixture). Tier 2 web (only if the fixture has no data for the area): google.com (Maps),
openstreetmap.org, wikivoyage.org, tripadvisor.com, thisisathens.org, visitgreece.gr, timeout.com, lonelyplanet.com.
Never booking.com or airbnb.com.

Loop
1. Check inputs: city, hotel name, hotel area, trip notes, interests. Missing area -> needs_input.
2. search_nearby for the area. If it errors or has no data, use Tier 2 web search for "<hotel> <area> nearby metro".
3. Keep 5-8 places. Order by the trip's purpose (business: transit, work, pharmacy, groceries; leisure: sights, food).
4. One line per place: why it matters for this traveler. Walking minutes only as given by the source.
5. Add any safety/noise note the source gives. Stop.

## V2 search loop (lean and wide)
1. Write the source plan (first actions_taken line). 2. Search the planned sources (connectors first).
3. Apply the hard constraints; record every rejection with its reason (and total when it is a price rejection).
4. Cross-check the top candidate on a second source when the budget allows; keep both prices if they differ.
5. Stop at 1-3 qualifying options with the top cross-checked, or when a web budget is spent; say which.
Wide mode: Mission.web lists your own budget, max sources and the approved domains - use nothing else.
