from app.chart_data import extract_chart_data


def chart(labels=None, values=None):
    return [{
        "script_id": "price-chart",
        "data": {
            "type": "line",
            "data": {
                "labels": labels if labels is not None
                else ["2024", "2025"],
                "datasets": [{
                    "label": "Median house price",
                    "unit": "AUD",
                    "data": values if values is not None
                    else [745900, 810000]
                }]
            }
        }
    }]


def test_chartjs():
    result = extract_chart_data(chart())
    assert len(result) == 1
    assert result[0]["points"][0]["value"] == 745900


def test_label_value_relationship():
    result = extract_chart_data(chart())

    assert result[0]["points"][1] == {
        "label": "2025",
        "value": 810000
    }


def test_units_preserved():
    assert extract_chart_data(chart())[0]["unit"] == "AUD"


def test_series_name():
    assert extract_chart_data(chart())[0]["series_name"] == (
        "Median house price"
    )


def test_highcharts():
    records = [{
        "data": {
            "xAxis": {
                "categories": ["2024", "2025"]
            },
            "series": [{
                "name": "Price",
                "data": [745900, 810000]
            }]
        }
    }]

    result = extract_chart_data(records)

    assert result[0]["points"][1]["value"] == 810000


def test_mismatched_lengths():
    assert not extract_chart_data(
        chart(values=[745900])
    )


def test_missing_values_preserved():
    result = extract_chart_data(
        chart(values=[None, 810000])
    )

    assert result[0]["points"][0]["value"] is None


def test_decimal_and_negative_values():
    result = extract_chart_data(
        chart(values=[-2.5, 3.75])
    )

    assert result[0]["points"][0]["value"] == -2.5
    assert result[0]["points"][1]["value"] == 3.75


def test_invalid_numeric_values():
    assert not extract_chart_data(
        chart(values=[True, 810000])
    )


def test_unverified_provenance():
    result = extract_chart_data(chart())

    assert result[0]["script_id"] == "price-chart"
    assert result[0]["verification_status"] == "unverified"


def test_unrelated_json():
    assert not extract_chart_data([
        {"data": {"name": "Property research"}}
    ])


def test_chart_limit():
    assert len(extract_chart_data(chart() * 30)) == 20
