# Data limitations (DataCo, Phase 2)

Each limitation lists what was measured, what it means for NEXUS, and how later phases handle it. Numbers come from `reports/phase2/data_quality_report.md`.

## L1. The late flag is mostly a function of shipping mode

- **Measured.** Scheduled days are fixed per mode (Same Day 0, First Class 1, Second Class 2, Standard 4). Real days are uniform within a mode (chi-square p = 0.87 Standard, 0.99 Second Class, 0.05 Same Day) and First Class always takes exactly 2 days. Late rate: First Class 95.3%, Second Class 76.7%, Same Day 46.2%, Standard 38.1%. A mode-only rule is right on 69.44% of orders. Late rate barely varies by market (54.1% to 55.3%).
- **Meaning.** The source looks generated with random transit times per mode. Features known at order time (product, customer, market, quantity, date) are unlikely to add much signal beyond mode.
- **Handling.** Phase 5 reports the mode-only rule as a baseline that every model must beat, and reports the actual lift honestly. Any synthetic carrier or route effect added for demo realism is kept in a separate, labelled target and never mixed into the metrics for the real label.

## L2. No actual delivery timestamp

- **Measured.** `shipping_date` always equals `order_date + days_real` (whole days) except Same Day orders, which always show 12 hours elapsed regardless of `days_real` (0 or 1).
- **Meaning.** "Real shipping days" is the only outcome; there is no separate dispatch and delivery date, and no intermediate tracking events.
- **Handling.** `core.shipments` stores promised and actual transit days. `shipment_events` (dispatch, in transit, delivered) are synthetic and derived from these durations, and are labelled so. For Same Day, `days_real` is the source of truth, not the timestamp.

## L3. Cancelled shipments carry late flag 0

- **Measured.** 4,423 order-item rows (1,650 of the 2,855 cancelled orders) have `days_real > days_scheduled` but flag 0; all are `Shipping canceled`. The flag is otherwise exact.
- **Handling.** Cancelled orders are excluded from delay-model training and from OTD (a cancelled shipment is neither on time nor late). They count in the cancellation-rate KPI.

## L4. Structural break from October 2017

- **Measured.** Median monthly units 11,463 before vs 2,124 after; orders become single-item (1.02 items per order); 18 products appear only after and 87 only before; only Europe and Pacific Asia remain; five departments (Book Shop, Discs Shop, Health and Beauty, Pet Shop, Technology) exist only after the break.
- **Handling.** Forecasting (Phase 7) uses 2015-01 to 2017-09 as the main training and backtest window. Products that exist only after the break get a naive baseline and are flagged "insufficient history". Dashboards show the break as an annotated event.

## L5. Market is confounded with time

- **Measured.** In 26 of 37 months every order goes to a single market.
- **Handling.** No causal reading of market effects. Time-based splits will also shift market mix; Phase 5 reports metrics by market to make this visible.
- **Effect on warehouses (found in Phase 7).** Because each order region maps to one serving warehouse, a product's demand jumps between warehouses in blocks of months. In the backtest, 39% to 54% of 13-week demand arrived at warehouses that had no demand for that product in the 4 weeks before the forecast. Phase 7 therefore forecasts at product level (accurate) and allocates to warehouses by recent share (inaccurate: 50% to 125% WAPE). Safety stock and stockout probability use the empirical spread of these errors, and stock left at warehouses that no longer get demand is flagged `not_served` and offered for redistribution.

## L6. Customer geography is the store, not the destination

- **Measured.** Customer country is only "EE. UU." or "Puerto Rico"; destination country matches the customer country on 7.83% of orders; latitude and longitude lie in the US/Puerto Rico store area while orders go to 164 countries.
- **Handling.** Destination analytics use `order_country`, `order_region` and `market`. Store coordinates are kept as origin-store context only. Destination coordinates for maps come from a country centroid lookup (derived, labelled) in Phase 3.

## L7. Missing supply-side entities

- **Measured.** No supplier, warehouse, carrier, route, inventory, purchase order, capacity or freight-cost columns exist.
- **Handling.** Generated synthetically under `data/synthetic/` with seeded, versioned generators (Phase 3), specified in `synthetic_data_requirements.md`. Every such row has `data_origin = 'synthetic'`. Module C, E (inventory part), F and I results are labelled as computed on synthetic operational data.

## L8. Redundant, constant and personal columns

- **Measured.** Six column pairs are identical on every row (for example `benefit_per_order` = `order_profit_per_order`). `customer_email`, `customer_password` are masked constants; `product_description` is empty; `product_status` is always 0. First name, last name and street are personal data.
- **Handling.** Redundant and constant columns are dropped in staging. Personal names and streets are not loaded at all (not needed for any requirement; privacy by default). The raw file stays untouched in `data/raw/`.

## L9. Single list price and rounded discount rate

- **Measured.** Each product has one price for the whole period. The discount rate is rounded to 2 decimals (true 0.055 shown as 0.06); 70 rows differ by more than that rounding.
- **Handling.** Price-volatility KPIs for suppliers (Module C) must come from synthetic purchase prices, not DataCo list prices. Staging recomputes the exact discount rate as `discount / sales` and keeps the published one for reference.

## L10. Naming and text issues

- **Measured.** Several names are misleading (`sales_per_customer` is item-level, `order_profit_per_order` is item-level). Text columns have trailing spaces (e.g. 17,925 `order_region` values). The file is Latin-1. City names repeat across countries (64 city names map to more than one country). Category name "Electronics" is used by two category ids (13 and 37).
- **Handling.** snake_case renaming with corrected meanings in the data dictionary; trimming in staging; Latin-1 decoding; cities keyed by (city, country); categories keyed by id, with the duplicate name disambiguated as "Electronics (13)" and "Electronics (37)".

## L11. Concentrated demand

- **Measured.** 8 of 118 products make up 80% of units; 31 products have 13 weeks of history or less.
- **Handling.** Phase 7 reports forecast accuracy separately for high-volume and long-tail series and does not average them into one headline number.

## L12. Same Day transit time is set by a noon cut-off, and order times sit on a fixed grid (found in Phase 4)

- **Measured** (`reports/phase4/eda_report.md`). Every Same Day order placed before 12:00 arrives in 0 days and every order placed from 12:00 arrives in 1 day, so Same Day lateness is fully determined by order hour. 83.8% of consecutive orders are exactly 21 minutes apart, and none are closer. On delivered shipments (cancellations removed) First Class is late 100% of the time; Phase 2's 95.3% counted cancelled orders, which are never late by definition.
- **Meaning.** More evidence that the source was generated by rules. Only two rules carry signal at order time: shipping mode and, for Same Day, the order hour. Inside Second and Standard Class no order-time feature is associated with lateness.
- **Handling.** Phase 5 uses three baselines (majority class, mode only, mode plus the Same Day cut-off) and must beat the strongest on a time-based hold-out. Order-time features that are exact rules are kept but reported as rules, not as learned insight.

## L13. The synthetic network leaves little cost to optimise (found in Phase 9)

- **Measured** (`reports/phase9/optimization_report.md`). Replanning Jul-Sep 2017 saves 0.2% of the cost of the purchase orders actually placed: 93.5% of those units already came from the cheapest allowed supplier. Within a region and shipping mode every outbound lane costs the same per unit, so carrier choice saves nothing on outbound legs, and no lane or supplier capacity binds when routing the quarter's demand.
- **Meaning.** The generator priced lanes by mode and distance and made primary suppliers cheapest, so cost optimisation has little to find here. The trade-offs that do show up are risk against cost (62.6% of units come from high or critical-risk suppliers; capping that at 40% costs 1.3%, at 30% 13.5%, below 25% it is infeasible) and time against cost.
- **Handling.** The report shows savings as measured, never inflated, and leads with the risk frontier and the scenarios. On real data the same models apply unchanged.

## L14. The document library is generated from the data it describes (Phase 10)

- **Measured.** All 50 documents are produced by `backend/app/rag/corpus.py` from the synthetic tables and the configs. Contract clauses repeat across suppliers with different numbers, and evaluation questions generated from the documents' facts share their wording.
- **Meaning.** Real contracts are longer, less uniform and written in many styles, so retrieval scores here are optimistic. Repetitive boilerplate is also a known weak spot: before near-duplicate collapsing, copies of one clause crowded out the passage a question needed.
- **Handling.** Generated and hand-written questions are reported separately. Lexical search uses BM25, so words common to every contract carry little weight. Near-duplicate chunks are collapsed, and titles name the supplier or carrier. The retrieval mode is chosen on a dev half, and only the test half is reported as the result.

## L15. Agent answers are limited to what the tools return (Phase 11)

- **Measured.** The agents can only call 13 registered tools with fixed queries; the evaluation in `reports/phase11/agent_report.md` uses 26 hand-written questions written by the developer who built the tools.
- **Meaning.** The number check confirms that every figure exists in the tool results, not that the sentence around it is true. In testing, a Groq executive summary that passed the check said all top suppliers had on-time rates below 65%, while one had 80.5%. Questions that need a calculation the tools do not offer (for example a difference between two months) are answered with the underlying figures, not the calculation, because the number check rejects new numbers. The evaluation set is small and not independent of the design, so its scores are indicative only.
- **Handling.** Every answer cites its tool results and says when data is synthetic; the executive report's summary is written by rules by default (Groq is opt-in); misses are listed in the report; Phase 15 adds a larger, independent evaluation set.


## L16. Alerts and scenarios inherit their inputs' limits (Phase 12)

- **Measured.** At 2018-01-29 the engine holds 28 unresolved alerts (26 seen in the last run, 2 kept open after one missed run). Only the shipment-delay alerts can be checked against outcomes: about 96% of alerted shipments were late, against 69% of all in-flight shipments, which is mostly the shipping-mode pattern of L1. Route-disruption and most demand-spike checks raised nothing, because lane assignment is synthetic and post-break demand is thin (L4).
- **Meaning.** Stockout, capacity, deterioration and concentration alerts at the last date cannot be verified, since the data ends on 2018-01-31. Scenario costs depend on two assumptions (lost sales at list price, delay at 1% of unit cost a day) and on a synthetic supplier, lane and capacity network; the inventory view covers only the 39 product-warehouse pairs with a live forecast and uses a normal approximation.
- **Handling.** Every alert stores its thresholds and data origin; thresholds are configurable and audited; every scenario shows the plan-unchanged and re-optimised columns side by side with the verifier's status; the report lists which alerts were checked against outcomes and which were not.

## L17. The API serves the 2018 data as if it were today (Phase 13)

- **Measured.** The API's "as of" date is 2018-01-29 (configs/api.yaml), the last full week of the data. The
  high-risk shipment KPI scores the 238 shipments still in flight at that date with the production delay model
  (82 of them above 0.60).
- **Meaning.** "Current" in every API response means 2018-01-29, not the real date. Filters that a table does
  not carry (for example risk category on order KPIs) are not applied and are listed under `ignored_filters`.
- **Handling.** Every response carries `as_of` and `data_origin`; tests check both.

## L18. What the web interface shows and does not show (Phase 14)

- **Measured.** The region map uses 23 approximate region centres from `configs/synthetic.yaml`. Transfer volumes
  between warehouses are not recorded. Stored delay scores cover only the January 2018 batch (2,037 shipments).
- **Meaning.** A point on the map is not a facility. Dashed transfer lines in the network view have no thickness
  scale. Shipments outside that batch have no stored score until one is asked for. Approving a proposal records a
  decision; it does not send an order to any other system.
- **Handling.** The pages say each of these where it matters, and every panel carries its data-source label.

## L19. What the evaluation does and does not prove (Phase 15)

- **Measured.** Results and sample sizes are in `reports/phase15/evaluation_report.md`, built from stored results. The analyst
  was asked three sets of questions with fixes between them, and the document search one set of 30.
- **Meaning.** The samples are small, so a few answers more or less change a share by several points. Claude graded the answers
  and also built the analyst; the last set was written by Claude too. The number check confirms that a figure exists in the
  tool result, not that the sentence around it is true: an answer can give the overall figure for a question about one market.
  Load was measured on one computer with the database beside the API. Groq can change or withdraw its models.
- **Handling.** Every answer, grade and reason is stored so that a person can check them. The demand forecast carries a warning
  wherever it is used after October 2017. Nothing the analyst says changes data without a person's approval.

## L20. What the deployment does and does not prove (Phase 16)

- Everything was started from an empty disk in Docker on one Windows computer, with and without HTTPS (local certificate). It
  has not run on a rented server or with a public certificate.
- The scheduled jobs repeat their work on data that ends in January 2018. They show that the schedule works, not how NEXUS
  behaves with new orders every day.
- Backups stay on the same machine until someone copies them away.
- Login limits are counted in the API's memory. They start again when it restarts and would not be shared between two copies.
