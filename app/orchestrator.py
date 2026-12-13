import asyncio
from collections import defaultdict
from app.global_resources import acquisition_slot
from urllib.parse import urlparse


class Orchestrator:
    def __init__(self, max_workers=5, per_domain=2, task_timeout=90):
        self.max_workers = max_workers
        self.per_domain = per_domain
        self.task_timeout = task_timeout
        self.stats = {"active": 0, "max_active": 0}

    async def run(self, batch, handoff, processor):
        """processor(source, task) is an async function that returns a dict.
        If the dict has a 'status' key, it becomes the task status."""
        sources = {s.source_id: s for s in handoff.sources}
        queue = asyncio.Queue()
        for task in batch.tasks:
            queue.put_nowait(task)

        results = {}
        domain_sems = defaultdict(lambda: asyncio.Semaphore(self.per_domain))

        async def worker(n):
            worker_id = f"WORKER-{n:03d}"
            while True:
                try:
                    task = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                src = sources[task.source_id]
                domain = urlparse(src.url).hostname or ""
                task.worker_id = worker_id

                async with domain_sems[domain]:
                    task.status = "processing"
                    self.stats["active"] += 1
                    self.stats["max_active"] = max(self.stats["max_active"], self.stats["active"])
                    try:
                        async with acquisition_slot():
                            result = await asyncio.wait_for(
                                processor(src, task),
                                timeout=self.task_timeout
                            )
                        results[task.source_id] = result
                        task.status = result.get("status", "success")
                    except asyncio.TimeoutError:
                        results[task.source_id] = {"status": "failed", "error_type": "timeout"}
                        task.status = "failed"
                    except Exception as e:
                        results[task.source_id] = {"status": "failed", "error_type": str(e)}
                        task.status = "failed"
                    finally:
                        self.stats["active"] -= 1

        await asyncio.gather(*[worker(i) for i in range(1, min(self.max_workers, len(batch.tasks)) + 1)])
        return results
