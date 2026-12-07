# Dataset source evaluation and selection (Phase 2)

Decision: **DataCo Smart Supply Chain (Mendeley Data v5, CC BY 4.0) is the primary and only public dataset loaded for the MVP.** Supplier, warehouse, carrier, inventory, purchase-order and cost data are generated synthetically around it (see `synthetic_data_requirements.md`). Phase 1's working hypothesis is confirmed.

Facts about DataCo below are measured by `scripts/profile_dataco.py` (full numbers in `reports/phase2/data_quality_report.md`). Facts about the other sources come from their published pages and were not profiled here, and they are marked as such.

## 1. Evaluation criteria

| Criterion | Why it matters for NEXUS |
| --- | --- |
| Shipment timing with promised vs actual | Target for Module B (delay prediction) |
| Order and product grain over time | Demand history for Module E |
| Supplier or seller entity | Module C needs real supplier behaviour if possible |
| Geography | Map views, route and network modelling (Modules A, D) |
| Size and time span | Enough rows for time-based splits and backtesting |
| Licence | Must allow use, modification and a public portfolio repository |
| Access | Reproducible download without personal credentials if possible |
| Quality | Missing values, leakage, internal consistency |

## 2. Candidates

| Source | Access and licence | What it offers | What it lacks | Verdict |
| --- | --- | --- | --- | --- |
| **DataCo Smart Supply Chain** (Mendeley Data `8gx2fvg2k6` v5; same data is mirrored on Kaggle) | Direct public download, no login. **CC BY 4.0** (read from the Mendeley API). Pinned by SHA-256. | 180,519 order items, 65,752 orders, 20,652 customers, 118 products, 164 destination countries, Jan 2015 to Jan 2018. Shipping mode, scheduled vs real shipping days, late flag, sales, discounts, profit. | No supplier, warehouse, carrier, inventory, PO, freight cost, actual delivery timestamp. Late flag is mostly determined by shipping mode (see section 4). | **Primary.** Only candidate covering orders, shipments, products, customers and demand in one consistent business model. |
| **Olist Brazilian E-Commerce** (Kaggle `olistbr/brazilian-ecommerce`) | Kaggle account required. CC BY-NC-SA 4.0 per the dataset page (non-commercial, share-alike). | Multi-table marketplace data with real sellers (a supplier proxy), purchase, carrier hand-off, delivered and estimated dates, geolocation, reviews. | Marketplace, not a manufacturer or distributor chain; no inventory or capacity; Brazil only; non-commercial licence. Not profiled in this phase. | **Not used in the MVP.** Kept as an optional benchmark for supplier-behaviour realism in Phase 6. It is never joined row-wise to DataCo: there is no shared key, product or customer. |
| **Supply Chain Shipment Pricing Data** (USAID SCMS, `a3rc-nmf6`) | Published as US Government open data on data.usaid.gov. **The download host did not resolve on 2026-12-07** (`getaddrinfo failed`), so the file could not be fetched from the official source. | About 10k health-commodity shipments with vendor, country, shipment mode, scheduled vs delivered dates, freight and insurance cost (per its documentation). | Health commodities only, different business, different time period, no demand history. | **Not used.** Its value would be freight-cost and vendor-lead-time distributions to calibrate synthetic data. Optional: if Rohit has a copy, place it in `data/raw/usaid_scms/` and it can be profiled with the same tools. |
| Public demand datasets (e.g. retail store-item demand) | Various | Long daily history | Not linked to DataCo products | **Not needed.** DataCo has 54 products with more than 104 weeks of history; see section 4. |

## 3. Why DataCo, and how it is used

1. **One coherent business model.** Orders, order items, shipments, products, categories, departments and customers come from the same company and the same ids. Nothing has to be stitched across unrelated sources, which the brief forbids.
2. **Licence allows the project.** CC BY 4.0 permits copying, modification and redistribution with attribution. The citation is in `configs/datasets.yaml` and the README.
3. **Reproducible access.** The script downloads directly from Mendeley Data and checks SHA-256 hashes, so nobody needs a Kaggle key.
4. **It has the target.** `late_delivery_risk` is defined exactly as `days_real > days_scheduled` on every non-cancelled row, so the label is well defined and auditable.
5. **Demand history exists.** 162 weeks, with 54 products covering more than two years, is enough for rolling-origin backtests in Phase 7.

How the real data maps to NEXUS entities (detail in `data_dictionary.md`):

| NEXUS table (Phase 3) | Built from DataCo | Origin |
| --- | --- | --- |
| `core.orders` | one row per `order_id` | real |
| `core.order_items` | one row per `order_item_id` | real |
| `core.shipments` | one row per order (one order = one shipment, verified) | real, plus synthetic warehouse/carrier/route links |
| `core.products`, `core.product_categories`, `core.departments` | product, category, department ids | real |
| `core.customers` | `customer_id` with segment and store location only, no names or street | real |
| `core.demand_history` | units by product and day (and by synthetic warehouse) | derived from real |
| suppliers, warehouses, carriers, routes, inventory, purchase orders, costs | not in DataCo | synthetic |

## 4. What the profiling changed in the plan

These findings are the reason Phase 2 exists; each affects a later phase.

| Finding (measured) | Consequence |
| --- | --- |
| Scheduled days are a fixed function of shipping mode; real days are statistically indistinguishable from uniform within each mode (chi-square p 0.87 to 0.99 for Standard and Second Class). First Class always takes 2 days against a 1-day promise, so 95% of its orders are late. A mode-only rule is right on 69.44% of orders. | Module B must report its lift over this mode-only baseline, not over a constant guess. If features available at order time add little, the honest result will say so (rule 14: never invent metrics). Phase 5 can use synthetic carrier and route effects to make the operational demo meaningful, but metrics on real and synthetic-augmented targets are reported separately. |
| `delivery_status`, `days_for_shipping_real`, `shipping_date`, `order_status` and profit fields are only known after the outcome or at extraction time. | Marked `at_prediction = no` in the dictionary; an automated leakage test in Phase 5 reads this list. |
| From 2017-10 the data changes regime: median monthly units drop from 11,463 to 2,124, orders become single-item, 18 products appear only after the break and 87 only before, and only Europe and Pacific Asia remain. | Phase 7 trains and backtests forecasting on 2015-01 to 2017-09 as the main window and treats the last four months as a separate regime, not as a demand collapse. |
| In 26 of 37 months all orders go to one market. | Market is confounded with time; it must not be read as a causal driver of delay or demand. EDA in Phase 4 states this. |
| Customer country is only USA or Puerto Rico while orders ship to 164 countries; latitude/longitude are store locations. | Maps show destination by `order_country`/`order_region`; store coordinates are used only as origin-store context. Warehouses are placed synthetically. |
| No supplier entity. | Suppliers are synthesised per department and category (Phase 1 risk "supplier proxy" is confirmed). Module C results will be labelled as demonstrating the method on synthetic supplier behaviour. |

## 5. Sources

- DataCo: https://data.mendeley.com/datasets/8gx2fvg2k6/5 (doi 10.17632/8gx2fvg2k6.5), licence read from the Mendeley public API.
- Olist: https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce
- USAID SCMS: https://data.amerigeoss.org/dataset/supply-chain-shipment-pricing-data (mirror of the data.usaid.gov record)
