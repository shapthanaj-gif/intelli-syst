import asyncio
import hashlib
import re


MAX_HTML_BYTES = 8 * 1024 * 1024


async def scroll_page(
    page,
    max_steps=5,
    wait_ms=500,
    timeout_seconds=6
):
    max_steps = min(5, max(0, max_steps))
    wait_ms = min(1000, max(100, wait_ms))
    timeout_seconds = min(6, max(1, timeout_seconds))

    result = {
        "steps": 0,
        "content_growth": False,
        "stop_reason": "step_limit",
        "completeness_verified": False
    }

    async def snapshot():
        return await page.evaluate("""
            () => ({
                height: document.documentElement.scrollHeight,
                text: document.body
                    ? document.body.innerText.slice(0, 200000)
                    : "",
                elements: document.getElementsByTagName("*").length
            })
        """)

    def signature(state):
        return (
            state["height"],
            state["elements"],
            hashlib.sha256(
                state["text"].encode("utf-8")
            ).hexdigest()
        )

    async def perform():
        previous = await snapshot()
        unchanged = 0

        for step in range(max_steps):

            if previous["elements"] > 50000:
                result["stop_reason"] = "dom_limit"
                return

            await page.evaluate("""
                () => window.scrollTo(
                    0,
                    document.documentElement.scrollHeight
                )
            """)

            result["steps"] += 1

            await asyncio.sleep(wait_ms / 1000)

            current = await snapshot()

            if len(current["text"]) > len(previous["text"]):
                result["content_growth"] = True

            if signature(current) == signature(previous):
                unchanged += 1
            else:
                unchanged = 0

            if unchanged >= 2:
                result["stop_reason"] = "content_stable"
                return

            previous = current

    try:
        await asyncio.wait_for(
            perform(),
            timeout=timeout_seconds
        )

    except asyncio.TimeoutError:
        result["stop_reason"] = "timeout"

    except Exception as exc:
        result["stop_reason"] = "scroll_error"
        result["error_type"] = type(exc).__name__

    return result

async def expand_public_content(page):
    """Bounded expansion of explicit disclosure controls, not navigation."""
    async def perform():
        await page.evaluate("""() => {
            for (const d of Array.from(document.querySelectorAll('details:not([open])')).slice(0, 12)) {
                d.open = true;
            }
        }""")
        controls=page.locator('button[aria-expanded="false"][aria-controls]:not([type="submit"])')
        for _ in range(4):
            count=min(await controls.count(),20)
            clicked=False
            for i in range(count):
                control=controls.nth(i)
                if not await control.is_visible():
                    continue
                label=(await control.inner_text(timeout=500)).strip()
                if not re.fullmatch(r"(?:read more|show more|load more|view more|expand|show details)",label,re.I):
                    continue
                if await control.evaluate("(e) => !!e.closest('form')"):
                    continue
                await control.click(timeout=800)
                await asyncio.sleep(.25)
                clicked=True
                break
            if not clicked:
                break
    try:
        await asyncio.wait_for(perform(), timeout=4)
    except Exception:
        pass
