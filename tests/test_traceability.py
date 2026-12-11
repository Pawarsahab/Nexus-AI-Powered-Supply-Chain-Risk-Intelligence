"""Every Phase 1 requirement names tests that exist."""

from scripts.traceability import load, markdown, problems


def test_every_requirement_has_an_existing_test():
    reqs = load()
    assert problems(reqs) == []
    assert "NFR-SEC-3" in markdown(reqs)


def test_a_renamed_test_or_a_missing_requirement_is_noticed():
    reqs = load()
    reqs["FR-P-1"] = {**reqs["FR-P-1"], "tests": ["api_integration::gone"]}
    del reqs["FR-P-2"]
    assert problems(reqs) == ["FR-P-2 has no entry", "FR-P-1: no test called api_integration::gone"]
