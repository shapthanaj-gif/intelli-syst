from bs4 import BeautifulSoup


def extract_svg_data(body):
    soup = BeautifulSoup(body, "html.parser")
    records = []

    for index, svg in enumerate(
        soup.find_all("svg", limit=30), 1
    ):
        labels = []
        titles = []
        descriptions = []

        for node in svg.find_all(
            ["text", "title", "desc"], limit=1000
        ):
            value = node.get_text(" ", strip=True)

            if not value:
                continue

            value = value[:2000]

            if node.name == "title":
                titles.append(value)

            elif node.name == "desc":
                descriptions.append(value)

            else:
                labels.append({
                    "text": value,
                    "x": node.get("x"),
                    "y": node.get("y"),
                    "transform": node.get("transform")
                })

        if not labels and not titles and not descriptions:
            continue

        records.append({
            "svg_index": index,
            "svg_id": svg.get("id"),
            "titles": titles,
            "descriptions": descriptions,
            "labels": labels,
            "view_box": svg.get("viewbox"),
            "aria_label": svg.get("aria-label"),
            "extraction_method": "svg_text",
            "verification_status": "unverified",
            "numeric_relationships_verified": False
        })

        if len(records) >= 20:
            break

    return records
