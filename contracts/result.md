# Result (specialist -> orchestrator), JSON only
{ "status": "success|partial|failed|needs_input", "options": [ {...fields per agent, always with source + retrieved_at} ], "rejected": [{item, reason}], "constraint_checks": {budget_ok, dates_ok, party_ok, stops_ok}, "unknowns": [], "actions_taken": [], "stop_reason": "", "suggested_next_action": "" }
Prices: {"total": number, "currency": "ILS"} - total for the whole party, never per person unless labeled.

## Fields tools/check_trip.py reads (must match exactly)
- flight option: price.total, stops, depart_date, return_date, travelers
- hotel option: total_price, check_in, check_out
- activities: options[0].known_total (sum of known prices)
- run folder runs/<id>/: trip.json {depart, return, travelers, max_stops, budget:{total}}, flight.json, hotel.json, activities.json
