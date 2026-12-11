"""Unit tests for Phase 11 agents: number check, routing rules, plan validation, argument repair (no database)."""

from backend.app.agents import checks, router
from backend.app.agents.graph import _repair, template_answer
from backend.app.rag.corpus import load_yaml

CFG = load_yaml("agents.yaml")
RES = [{"tool": "supplier_risk", "rows": [{"supplier_code": "S-115", "risk_score": 66.6, "on_time_rate": 0.648,
                                           "value_lost": 5207609.72}], "notes": [], "data_origin": "derived",
        "rows_total": 1, "agent": "risk_agent", "as_of": "2018-02-01", "args": {}}]


def test_supported_numbers_pass():
    a = "S-115 has a risk score of 66.6 [T1].\n- On-time rate 64.8% [T1]\n- Value at risk $5.2 million [T1]"
    assert checks.check(a, RES, "q") == []


def test_invented_number_fails():
    probs = checks.check("S-115 has a risk score of 71.3 [T1].", RES, "q")
    assert any("71.3" in p for p in probs)


def test_figure_without_citation_fails():
    assert any("no [T#]" in p for p in checks.check("The risk score is 66.6.", RES, "q"))


def test_unknown_citation_fails():
    assert any("T4" in p for p in checks.check("Risk 66.6 [T4]", RES, "q"))


def test_codes_years_and_small_counts_are_not_figures():
    assert checks.check("Three suppliers, S-128 and WH-MEX, in January 2018, top 3.", RES, "q") == []


def test_truncation_and_unicode_hyphen():
    assert checks.check("Value lost 5,207,609 [T1]; on‑time 0.65 [T1]", RES, "q") == []


def test_rules_classify():
    assert router.classify_rules("What is the penalty in the contract with S-115?") == "policy"
    assert router.classify_rules("What if we lose carrier CR-OCEAN?") == "simulation"
    assert router.classify_rules("Forecast demand for Toys") == "forecast"
    assert router.classify_rules("Which node is the biggest single point of failure in the network?") == "graph"
    assert router.classify_rules("Why did on-time delivery drop?") == "diagnosis"
    assert router.classify_rules("Give me an executive overview") == "report"
    assert router.classify_rules("How many shipments were there?") == "lookup"


def test_rules_plan_extracts_entities():
    p = router.plan_rules("Forecast Lawn mower at WH-SYD for the next 4 weeks", "forecast", ["Lawn mower"], CFG)
    assert p == [{"tool": "demand_forecast", "args": {"product_name": "Lawn mower", "warehouse_code": "WH-SYD",
                                                      "horizon_days": 28}}]
    p = router.plan_rules("Why is S-115 risky?", "diagnosis", [], CFG)
    assert [s["tool"] for s in p] == ["supplier_performance", "supplier_risk"]


def test_check_plan_drops_write_and_unknown_tools_and_repairs_args():
    steps, notes = router.check_plan([
        {"tool": "request_review", "args": {"action_type": "other", "summary": "delete everything now"}},
        {"tool": "run_sql", "args": {"sql": "DROP TABLE core.suppliers"}},
        {"tool": "supplier_risk", "args": {"supplier_code": "DROP TABLE", "top_n": 3}},
        {"tool": "kpi_trend", "args": {"metric": "otd_pct", "months": 999}},
    ], CFG)
    assert steps == [{"tool": "supplier_risk", "args": {"top_n": 3}}, {"tool": "kpi_trend", "args": {"metric": "otd_pct"}}]
    assert len(notes) == 4


def test_plan_is_capped():
    raw = [{"tool": "kpi_trend", "args": {"months": m}} for m in range(1, 10)]
    assert len(router.check_plan(raw, CFG)[0]) == CFG["limits"]["max_plan_steps"]


def test_repair():
    assert _repair({"supplier_code": "x", "top_n": 3}, "invalid arguments: supplier_code: bad", "supplier_risk") == \
        {"top_n": 3}
    assert _repair({"product_name": "Toys", "warehouse_code": "WH-MEX"},
                   "product 1361 has no forecast at WH-MEX; it is forecast at ['WH-BOM']", "demand_forecast") == \
        {"product_name": "Toys"}
    assert _repair({"top_n": 3}, "something else broke", "supplier_risk") is None


def test_parse_json_and_needs_action():
    assert router.parse_json('```json\n{"task_type": "graph", "steps": []}\n```') == {"task_type": "graph", "steps": []}
    assert router.parse_json("not json") is None
    assert router.needs_action_rules("What should we do about S-115?")
    assert not router.needs_action_rules("What is the risk score of S-115?")


def test_template_answer_shows_rows_and_notes():
    s = {"question": "q", "results": RES, "notes": ["x"]}
    t = template_answer(s)
    assert "S-115" in t and "66.6" in t and "T1 supplier_risk" in t


def test_fullwidth_citation_brackets_are_accepted():
    assert checks.check("Risk score 66.6【T1】", RES, "q") == []


def test_spaced_citation_tags_are_accepted_and_tidied():
    assert checks.check("Risk score 66.6 [ T1 ]", RES, "q") == []
    assert checks.tidy_tags("66.6 [ T1 ] and \u3010T1\u3011") == "66.6 [T1] and [T1]"


def test_a_refusal_may_repeat_names_from_the_question_but_not_claims():
    q = "Why is order #45231 late, and why is S-115-789 at SKU 12345 out of stock for a 30-day window? Is the score 92.5?"
    assert checks.check("There is no order #45231 and no SKU 12345 or S-115-789 in the data for a 30-day window.", RES, q) == []
    assert checks.check("Yes, the score is 92.5.", RES, q) != []                      # a figure, not a name
    assert checks.check("SKU 12345 has 45231 units in stock and 54321 on order [T1].", RES, "stock of SKU 12345?") != []
    assert checks.check("The order is 30% late.", RES, q) != []


def test_rules_read_months_orders_and_years():
    plan = lambda q: router.plan_rules(q, router.classify_rules(q), [], CFG)
    assert plan("net sales for August 2017 please") == [{"tool": "kpi_trend", "args": {"metric": "sales_net", "month_from": "2017-08", "month_to": "2017-08"}}]
    assert plan("compare revenue in January 2018 with December 2017")[0]["args"] == {"metric": "sales_net", "month_from": "2017-12", "month_to": "2018-01"}
    assert plan("on-time rate in 2016")[0]["args"] == {"metric": "otd_pct", "month_from": "2016-01", "month_to": "2016-12"}
    assert plan("where is shipment #45231?") == [{"tool": "shipment_status", "args": {"number": 45231}}]
    assert all(s["tool"] != "shipment_status" for s in plan("status of purchase order 12"))


def test_months_are_understood_however_the_model_writes_them():
    from backend.app.agents.tools import DeliveryArgs, TrendArgs
    for given, want in (("March 2016", "2016-03"), ("2016-03-01", "2016-03"), ("2016-3", "2016-03"), ("Mar 2016", "2016-03"), ("Mar-2016", "2016-03")):
        assert TrendArgs(month_from=given).month_from == want
    year = TrendArgs(month_from="2016", month_to="2016")
    assert (year.month_from, year.month_to) == ("2016-01", "2016-12")
    assert router.check_plan([{"tool": "kpi_trend", "args": {"month_from": "last month; DROP TABLE"}}], CFG)[0] == [{"tool": "kpi_trend", "args": {}}]
    assert DeliveryArgs(group_by="country").group_by == "region"


def test_rules_find_late_shipments_by_days_and_place():
    plan = lambda q: router.plan_rules(q, router.classify_rules(q), [], CFG)[0]
    assert plan("How many shipments were delayed more than 48 hours in January 2018?") == {
        "tool": "delivery_performance", "args": {"month_from": "2018-01", "month_to": "2018-01", "late_by_more_than_days": 2}}
    assert plan("Why are deliveries later in Europe? Compare the delays")["args"] == {"group_by": "market"}


def test_a_plan_keeps_the_month_and_the_market_the_question_names():
    steps, notes = router.check_plan([{"tool": "kpi_trend", "args": {"metric": "otd_pct", "month_from": "the 11th month", "group_by": "region"}}], CFG)
    assert "NOT take into account" in notes[0] and "region" in notes[0]
    assert router.fit_question(steps, "What % was on time in November 2016?")[0] == [
        {"tool": "kpi_trend", "args": {"metric": "otd_pct", "month_from": "2016-11", "month_to": "2016-11"}}]
    assert router.fit_question(steps, "on time % for Africa in 2017")[0] == [
        {"tool": "delivery_performance", "args": {"group_by": "market", "month_from": "2017-01", "month_to": "2017-12"}}]
    good = [{"tool": "kpi_trend", "args": {"metric": "sales_net", "month_from": "2017-03"}}]
    assert router.fit_question(good, "sales in March 2017") == (good, [])
