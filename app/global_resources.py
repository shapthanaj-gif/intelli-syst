"""Process-wide resource limits for local research execution."""

import asyncio
import os
import threading
from contextlib import asynccontextmanager

MAX_ACQUISITIONS = max(
    1,
    min(20, int(os.getenv("AXIO_GLOBAL_ACQUISITIONS", "5")))
)

_ACQUISITION_SLOTS = threading.BoundedSemaphore(
    MAX_ACQUISITIONS
)

@asynccontextmanager
async def acquisition_slot():
    while not _ACQUISITION_SLOTS.acquire(blocking=False):
        await asyncio.sleep(0.05)

    try:
        yield
    finally:
        _ACQUISITION_SLOTS.release()
