"""Checks on the alert engine that use what happened after each as-of date (allowed here because this
is evaluation, not alerting): how many of the in-flight shipments behind shipment-delay alerts were in
fact delivered late, against all in-flight shipments at the same date."""

from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import Engine, text

from backend.app.alerts.engine import thresholds

_SQL = """
WITH ev AS (
    SELECT shipment_id, min(event_ts) FILTER (WHERE event_type = 'created') AS created_ts,
           min(event_ts) FILTER (WHERE event_type IN ('delivered', 'cancelled')) AS closed_ts
    FROM core.shipment_events GROUP BY shipment_id),
pred AS (
    SELECT DISTINCT ON (p.shipment_id) p.shipment_id, p.probability::float AS probability
    FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
    WHERE m.name = 'shipment_delay' AND m.stage = 'production' ORDER BY p.shipment_id, p.predicted_at DESC)
SELECT s.shipment_id, s.warehouse_code, s.shipping_mode, s.is_late, s.is_cancelled, pred.probability
FROM ev JOIN pred USING (shipment_id) JOIN analytics.v_shipments s USING (shipment_id)
WHERE ev.created_ts < :t AND (ev.closed_ts IS NULL OR ev.closed_ts >= :t)"""


def shipment_delay_outcomes(engine: Engine, cfg: dict, dates: list[str]) -> pd.DataFrame:
    p = thresholds(engine, cfg)["shipment_delay"]
    rows = []
    for d in dates:
        with engine.connect() as c:
            s = pd.read_sql(text(_SQL), c, params={"t": date.fromisoformat(d)})
        s = s[~s["is_cancelled"]]
        hit = s[s["probability"] >= p["min_probability"]]
        size = hit.groupby(["warehouse_code", "shipping_mode"])["shipment_id"].transform("size")
        alerted = hit[size >= p["min_shipments"]]
        rows.append({"as_of": d, "in_flight": len(s), "in_flight_late_rate": round(float(s["is_late"].mean()), 4) if len(s) else None,
                     "alerted_shipments": len(alerted),
                     "alerted_late_rate": round(float(alerted["is_late"].mean()), 4) if len(alerted) else None,
                     "not_alerted_late_rate": round(float(s.loc[~s["shipment_id"].isin(alerted["shipment_id"]), "is_late"].mean()), 4)
                     if len(s) > len(alerted) else None})
    out = pd.DataFrame(rows)
    tot = out["alerted_shipments"].sum()
    if tot:
        out.attrs["pooled_alerted_late_rate"] = round(float((out["alerted_shipments"] * out["alerted_late_rate"].fillna(0)).sum() / tot), 4)
        out.attrs["pooled_in_flight_late_rate"] = round(float((out["in_flight"] * out["in_flight_late_rate"]).sum() / out["in_flight"].sum()), 4)
    return out
