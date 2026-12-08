"""Rule-based recommended intervention for a scored shipment (FR-B-7).

Rules read the shipment's own order-time facts and its top drivers; the first matching rule wins.
They are deliberately simple and explainable; Phase 12 alerting reuses them.
"""

from __future__ import annotations


def recommend(row: dict, band: str, top_features: list[dict]) -> str:
    drivers = {f["feature"] for f in top_features if f["contribution"] > 0}
    if band == "low":
        return "No action: low delay risk."
    if row.get("shipping_mode") == "First Class" and row.get("promised_transit_days", 0) <= 1:
        return ("First Class promise is 1 day but this service has always taken 2: re-quote the promise "
                "to the customer or book an express upgrade.")
    if row.get("same_day_after_noon") == 1:
        return ("Same Day order placed after the 12:00 cut-off: confirm next-day delivery with the customer "
                "or prioritise picking before the last dispatch.")
    if "carrier_code" in drivers:
        return f"Carrier {row.get('carrier_code')} is driving the risk: move the shipment to an alternative carrier on this lane."
    if "route_prev_week_utilisation" in drivers and row.get("route_prev_week_utilisation", 0) >= 0.8:
        return "The route ran near capacity last week: split the shipment or book an alternative route."
    if "route_distance_km" in drivers:
        return "Long route: ship from a closer warehouse if stock allows."
    if row.get("shipping_mode") == "Second Class":
        return "Second Class is late most of the time: offer an upgrade or extend the promised date by a day."
    if band in ("high", "critical"):
        return "Notify the customer proactively and track the shipment daily until delivery."
    return "Monitor: medium delay risk."
