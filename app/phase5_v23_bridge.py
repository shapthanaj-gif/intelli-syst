import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".nli_venv" / "Scripts" / "python.exe"
WORKER = ROOT / "criterion_v23ef_worker.py"


async def verify_requirement(
    requirement, context, timeout=120
):

    if (
        not isinstance(requirement, str)
        or not isinstance(context, str)
        or len(requirement) > 2000
        or len(context) > 12000
    ):
        return {
            "status": "invalid_input",
            "production_eligible": False,
        }

    process = None

    try:

        process = await asyncio.create_subprocess_exec(
            str(PYTHON),
            str(WORKER),
            cwd=str(ROOT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        payload = json.dumps({
            "requirement": requirement,
            "context": context,
        }).encode("utf-8")

        stdout, stderr = await asyncio.wait_for(
            process.communicate(payload),
            timeout=timeout
        )

        if process.returncode != 0:
            raise RuntimeError("Worker failed")

        result = json.loads(stdout.decode("utf-8"))

        result["production_eligible"] = False

        return result

    except asyncio.CancelledError:

        if process and process.returncode is None:
            process.kill()
            await process.communicate()

        raise

    except Exception as exc:

        if process and process.returncode is None:
            process.kill()
            await process.communicate()

        return {
            "status": "error",
            "error": repr(exc),
            "production_eligible": False,
        }
