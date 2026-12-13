from app.content_quality import assess_content


def test_empty_content():
    result = assess_content("")
    assert result["classification"] == "inadequate"


def test_navigation_only():
    result = assess_content(
        "Home\nMenu\nSearch\nLogin"
    )
    assert result["classification"] == "inadequate"


def test_access_challenge():
    result = assess_content(
        "Access denied. Verify you are human."
    )
    assert result["possible_access_challenge"]
    assert result["classification"] == "inadequate"


def test_short_numerical_observation():
    result = assess_content(
        "Median house price: $745,900."
    )
    assert result["numeric_context"]
    assert result["classification"] == (
        "short_structured_candidate"
    )


def test_short_research_observation():
    result = assess_content("Useful observation.")
    assert result["classification"] == "partial"


def test_structured_record():
    result = assess_content(
        "Median price: 745900",
        content_type="api"
    )
    assert result["structured_candidate"]


def test_substantial_content():
    text = "\n".join(
        f"Research observation {i} records changes "
        "in residential property prices during the survey."
        for i in range(20)
    )
    result = assess_content(text)
    assert result["classification"] == "substantial"


def test_repeated_content():
    result = assess_content(
        "\n".join(["Loading information"] * 100)
    )
    assert result["repetition_ratio"] > 0.9
    assert result["classification"] != "substantial"


def test_prefer_longer_meaningful_extraction():
    from app.content_quality import prefer_extraction

    old = " ".join(
        f"Research observation {i}." for i in range(100)
    )

    new = old + " " + " ".join(
        f"Additional measurement {i}."
        for i in range(100, 200)
    )

    assert prefer_extraction(old, new)


def test_prefer_reject_lost_numbers():
    from app.content_quality import prefer_extraction

    old = "Median price is 745900 dollars."

    new = "Median price is 800000 dollars. " + (
        "Additional research information. " * 20
    )

    assert not prefer_extraction(old, new)


def test_prefer_reject_navigation():
    from app.content_quality import prefer_extraction

    assert not prefer_extraction(
        "Median price is 745900 dollars.",
        "Home\nMenu\nSearch\nLogin"
    )
