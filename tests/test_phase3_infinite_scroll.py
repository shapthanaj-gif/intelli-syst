import pytest

from app.infinite_scroll import scroll_page


class FakePage:

    def __init__(
        self,
        growth_steps=0,
        elements=100,
        fail=False
    ):
        self.steps = 0
        self.growth_steps = growth_steps
        self.elements = elements
        self.fail = fail

    async def evaluate(self, script):

        if self.fail:
            raise RuntimeError("Browser failure")

        if "window.scrollTo" in script:
            self.steps += 1
            return None

        growth = min(
            self.steps,
            self.growth_steps
        )

        return {
            "height": 1000 + growth * 500,
            "text": "Research observation " * (10 + growth),
            "elements": self.elements + growth
        }


@pytest.mark.asyncio
async def test_static_content():
    page = FakePage()

    result = await scroll_page(
        page, wait_ms=100
    )

    assert result["steps"] == 2
    assert result["stop_reason"] == "content_stable"


@pytest.mark.asyncio
async def test_dynamic_content_growth():
    page = FakePage(growth_steps=2)

    result = await scroll_page(
        page, wait_ms=100
    )

    assert result["content_growth"] is True
    assert result["steps"] == 4


@pytest.mark.asyncio
async def test_scroll_limit():
    page = FakePage(growth_steps=100)

    result = await scroll_page(
        page, max_steps=5, wait_ms=100
    )

    assert result["steps"] == 5
    assert result["stop_reason"] == "step_limit"


@pytest.mark.asyncio
async def test_maximum_limit_enforced():
    page = FakePage(growth_steps=100)

    result = await scroll_page(
        page, max_steps=100, wait_ms=100
    )

    assert result["steps"] == 5


@pytest.mark.asyncio
async def test_dom_limit():
    page = FakePage(elements=60000)

    result = await scroll_page(page)

    assert result["steps"] == 0
    assert result["stop_reason"] == "dom_limit"


@pytest.mark.asyncio
async def test_browser_error():
    page = FakePage(fail=True)

    result = await scroll_page(page)

    assert result["stop_reason"] == "scroll_error"


@pytest.mark.asyncio
async def test_no_false_completeness_claim():
    page = FakePage()

    result = await scroll_page(
        page, wait_ms=100
    )

    assert result["completeness_verified"] is False


@pytest.mark.asyncio
async def test_zero_scroll_steps():
    page = FakePage()

    result = await scroll_page(
        page, max_steps=0
    )

    assert result["steps"] == 0
