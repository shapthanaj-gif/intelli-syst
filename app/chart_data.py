import math


def valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and (
            isinstance(value, int)
            or math.isfinite(value)
        )
    )


def extract_chart_data(embedded_records):
    charts = []

    for record in embedded_records:
        data = record.get("data")

        if not isinstance(data, dict):
            continue

        candidates = [data]

        if isinstance(data.get("data"), dict):
            candidates.append(data["data"])

        for config in candidates:
            labels = config.get("labels")

            if labels is None:
                axis = config.get("xAxis", {})
                if isinstance(axis, dict):
                    labels = axis.get("categories")

            series = config.get("datasets")

            if series is None:
                series = config.get("series")

            if not isinstance(labels, list):
                continue

            if not isinstance(series, list):
                continue

            if not labels or len(labels) > 5000:
                continue

            if not all(
                isinstance(x, str) or valid_number(x)
                for x in labels
            ):
                continue

            for dataset in series:
                if not isinstance(dataset, dict):
                    continue

                values = dataset.get("data")

                if not isinstance(values, list):
                    continue

                if len(values) != len(labels):
                    continue

                if not all(
                    valid_number(v) or v is None
                    for v in values
                ):
                    continue

                charts.append({
                    "chart_type": data.get("type"),
                    "series_name": dataset.get(
                        "label", dataset.get("name")
                    ),
                    "unit": dataset.get("unit"),
                    "script_id": record.get("script_id"),
                    "script_index": record.get("script_index"),
                    "points": [
                        {"label": label, "value": value}
                        for label, value in zip(labels, values)
                    ],
                    "extraction_method": "structured_chart_data",
                    "verification_status": "unverified"
                })

                if len(charts) >= 20:
                    return charts

    return charts
