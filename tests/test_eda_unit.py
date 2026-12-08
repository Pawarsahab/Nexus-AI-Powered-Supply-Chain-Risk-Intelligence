"""Unit tests for the Phase 4 statistics helpers (no database needed)."""

import numpy as np
import pandas as pd
import pytest

from pipelines.eda.analysis import baseline_rules, cramers_v, late_by, wilson_ci


def test_cramers_v_perfect_and_null_association():
    x = pd.Series(["a"] * 50 + ["b"] * 50)
    v, p, k = cramers_v(x, x.map({"a": 0, "b": 1}))
    assert k == 2 and v == pytest.approx(1.0, abs=0.03) and p < 1e-10
    rng = np.random.default_rng(0)
    v0, p0, _ = cramers_v(pd.Series(rng.integers(0, 3, 5000)), pd.Series(rng.integers(0, 2, 5000)))
    assert v0 < 0.05 and p0 > 0.01


def test_cramers_v_single_level_is_nan():
    v, p, k = cramers_v(pd.Series(["a"] * 10), pd.Series([0, 1] * 5))
    assert np.isnan(v) and np.isnan(p) and k == 1


def test_wilson_interval_contains_estimate_and_stays_in_bounds():
    lo, hi = wilson_ci(np.array([0, 5, 10]), np.array([10, 10, 10]))
    assert np.all(lo >= -1e-12) and np.all(hi <= 1 + 1e-12)
    assert lo[1] < 0.5 < hi[1]
    assert hi[0] > 0 and lo[2] < 1          # never a zero-width interval at the edges


def _toy():
    # Same Day: before noon on time, from noon late. Standard: mostly on time. First: always late.
    rows = [("Same Day", h, int(h >= 12)) for h in range(24)] + \
           [("Standard Class", 10, 0)] * 30 + [("Standard Class", 10, 1)] * 10 + [("First Class", 9, 1)] * 20
    df = pd.DataFrame(rows, columns=["shipping_mode", "order_hour", "is_late"])
    df["is_cancelled"] = False
    return df


def test_baseline_rules_rank_as_expected():
    b = baseline_rules(_toy()).set_index("rule")["accuracy"]
    # 84 rows, 42 late: majority predicts late everywhere (42 right); mode rule gets Same Day 12,
    # Standard 30, First 20 right; adding the noon cut-off gets all 24 Same Day right.
    assert b["always predict the majority class"] == pytest.approx(42 / 84, abs=1e-4)
    assert b["shipping mode only"] == pytest.approx(62 / 84, abs=1e-4)
    assert b["shipping mode + Same Day order hour >= 12"] == pytest.approx(74 / 84, abs=1e-4)


def test_late_by_excludes_cancelled():
    df = _toy()
    df.loc[df.index[:5], "is_cancelled"] = True
    t = late_by(df, "shipping_mode")
    assert t["delivered"].sum() == len(df) - 5
    assert t.loc["First Class", "late_rate"] == 1.0
