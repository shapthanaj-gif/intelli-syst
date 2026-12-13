import pytest

from playwright.async_api import async_playwright
from app.infinite_scroll import scroll_page
from app.processors import process_html


@pytest.mark.asyncio
async def test_real_chromium_infinite_scroll():

    html = """
    <html>
    <body>
        <main id="records">
            <h1>Residential property statistics</h1>
            <p>2023 median price: 700000</p>
            <div style="height: 1500px"></div>
        </main>

        <script>
            let loaded = 0;

            window.addEventListener("scroll", () => {

                if (loaded >= 3) return;

                if (
                    window.innerHeight + window.scrollY
                    >= document.documentElement.scrollHeight - 10
                ) {
                    loaded++;

                    const record = document.createElement("p");

                    record.textContent =
                        (2023 + loaded) +
                        " median price: " +
                        (700000 + loaded * 50000);

                    document.getElementById("records")
                        .appendChild(record);

                    const spacer = document.createElement("div");
                    spacer.style.height = "1000px";

                    document.getElementById("records")
                        .appendChild(spacer);
                }
            });
        </script>
    </body>
    </html>
    """

    async with async_playwright() as playwright:

        browser = await playwright.chromium.launch(
            headless=True
        )

        try:
            page = await browser.new_page(
                viewport={
                    "width": 1280,
                    "height": 720
                }
            )

            await page.set_content(html)

            before = await page.content()

            assert "2023 median price: 700000" in before
            assert "2026 median price: 850000" not in before

            result = await scroll_page(
                page,
                max_steps=5,
                wait_ms=500
            )

            after = await page.content()

            assert result["content_growth"] is True

            extracted = process_html(
                after.encode("utf-8"),
                "https://example.com/research"
            )

            text = extracted["text"]

            assert "2023 median price: 700000" in text
            assert "2024 median price: 750000" in text
            assert "2025 median price: 800000" in text
            assert "2026 median price: 850000" in text

            assert result["steps"] <= 5
            assert result["completeness_verified"] is False

            print("Scrolling diagnostics:", result)
            print("Extracted content:", text)

        finally:
            await browser.close()
