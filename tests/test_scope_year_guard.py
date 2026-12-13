from app.scope_guard import preserves_years, request_scope
from app.phase5_verification import anchored_followup

def test_unspecified_year_rejected():
    assert not preserves_years("prices 2023-2024", "property prices")

def test_explicit_year_allowed():
    assert preserves_years("prices 2024", request_scope({"topic":"prices","headings":["2024"]}))

def test_followup_does_not_add_year():
    assert "2023" not in anchored_followup("property prices","median price","2023 data")

def test_followup_preserves_requested_year():
    assert "2024" in anchored_followup("prices 2024","median price","2024 data")

