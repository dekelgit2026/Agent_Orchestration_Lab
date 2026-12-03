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
