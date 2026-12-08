# ADR 0005: Demand forecasting grain and inventory policy (Phase 7)

Status: accepted, 2026-12-08.

## Context

Module E needs 30/60/90-day forecasts (FR-E-3), a rolling-origin backtest (FR-E-4), a model per series group (FR-E-5), and safety stock, reorder points and stockout probability per product and warehouse (FR-E-6, FR-E-7).

Three facts in the data shape the design:

- **Demand is concentrated (L11).** 9 products carry most units, and most products sell a few units a week.
- **The regime changes in October 2017 (L4).** After that date the products, markets and order sizes are different.
- **Warehouse demand rotates (L5).** A product's demand moves between serving warehouses in blocks of months, because the dataset sends whole periods to one market. Product totals are stable.

## Decision

1. **Forecast at product-week grain, then allocate.** Each warehouse gets the product forecast times its share of the product's last 4 weeks. Product-day and product-warehouse-week aggregates are built too (FR-E-1). Forecasting each warehouse directly would mostly be trying to predict the market rotation, which nothing in the history signals.
2. **Rolling-origin backtest inside the pre-break window.** There are 6 origins, 6 weeks apart, with a 13-week horizon. The last horizon ends the week before the break. Models refit at every origin. Series groups are decided at each origin from past data only.
3. **Candidates per group, selected on backtest WAPE.**
   - High-volume: naive, seasonal naive, moving average, Holt-Winters, SARIMA and a global LightGBM.
   - Long tail: the non-seasonal models and LightGBM.
   - Short history: naive and moving average.

   Naive is always a candidate, so a chosen model is never worse than naive on the backtest. Accuracy is reported per group and never blended (L11).
4. **Live forecasts use the post-break regime only.** Statistical models see only weeks from 2017-10-02. LightGBM trains on all past weeks, with a post-break flag as a feature. The partial last week (Jan 29 to 31, 2018) is dropped.
5. **Inventory policy uses the empirical error distribution.**
   - Protection period: supplier lead time plus inbound transit days, rounded up to weeks, plus one review week. This matches the Phase 3 simulation.
   - Safety stock: z × σ of lead-time demand, where σ is the product of expected demand and the standard deviation of the actual-to-forecast ratio for that horizon in the backtest. Reorder point: expected demand plus safety stock (FR-E-6).
   - Stockout probability: read from the same empirical ratio distribution, not from a normal curve. The ratio is heavily skewed by the rotation (FR-E-7).
6. **Out-of-sample checks.** Intervals and stockout probabilities are fitted on the first 3 origins and judged on the last 3. The report shows the coverage, the calibration table, the Brier score and the cycle service level actually achieved.
7. **Redistribution candidates are greedy.** Surplus moves to deficit, cheapest lane first, and the candidates are stored for the Phase 9 optimiser (FR-E-8).

## Consequences

- Product-level accuracy is good for high-volume products. Warehouse-level accuracy is poor, and the report says so. Safety stocks are large relative to expected demand because the rotation makes warehouse demand very uncertain.
- The live run has no high-volume products, because no post-break product has two years of history. Its forecasts come from the long-tail and short-history models.
- Running the ETL again clears forecasts, policies and candidates. Run `python scripts/forecast_demand.py` afterwards.
