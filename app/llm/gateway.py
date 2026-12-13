
import asyncio
import logging
import json
import re
import time
from typing import Optional, Type, TypeVar

import httpx
from pydantic import BaseModel

from app.config.settings import get_settings
from app.monitoring.metrics import LLM_DURATION, LLM_REQUESTS


log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# ==========================================================
# Exceptions
# ==========================================================

class LLMGatewayError(RuntimeError):
    pass


class BudgetExceeded(LLMGatewayError):
    pass


# ==========================================================
# Text generation schema
# ==========================================================

class TextGenerationResult(BaseModel):
    text: str


# ==========================================================
# JSON extraction
# ==========================================================

def _extract_json_block(text: str) -> str:
    """
    Extract JSON from model output.

    Supports plain JSON, markdown fences,
    and complete thinking blocks.
    """

    if not text:
        return ""

    cleaned = text.strip()

    # Prefer complete, valid JSON without modifying its content.
    try:
        json.loads(cleaned)
        return cleaned
    except json.JSONDecodeError:
        pass

    cleaned = re.sub(
        r"<think>.*?</think>",
        "",
        cleaned,
        flags=re.S,
    ).strip()

    fence = re.search(
        r"```(?:json)?\s*([\s\S]*?)```",
        cleaned,
    )

    if fence:
        return fence.group(1).strip()

    obj_start = cleaned.find("{")
    arr_start = cleaned.find("[")

    if obj_start == -1 and arr_start == -1:
        return cleaned

    if obj_start != -1 and (
        arr_start == -1 or obj_start < arr_start
    ):
        end = cleaned.rfind("}")

        return (
            cleaned[obj_start:end + 1]
            if end > obj_start
            else cleaned[obj_start:]
        )

    end = cleaned.rfind("]")

    return (
        cleaned[arr_start:end + 1]
        if end > arr_start
        else cleaned[arr_start:]
    )


# ==========================================================
# Qwen3 raw prompt builder
# ==========================================================

def _sanitize_prompt_content(text: str) -> str:
    """
    Prevent supplied content from inserting literal
    Qwen chat-template control markers.

    This is not a complete prompt-injection defense.
    """

    replacements = {
        "<|im_start|>": "[im_start]",
        "<|im_end|>": "[im_end]",
        "<think>": "[think]",
        "</think>": "[/think]",
    }

    for original, replacement in replacements.items():
        text = text.replace(original, replacement)

    return text


def _build_raw_prompt(
    system_prompt: str,
    user_prompt: str,
) -> str:
    """
    Build a Qwen3-compatible raw prompt with a
    prefilled closed thinking block.
    """

    system_prompt = _sanitize_prompt_content(
        system_prompt
    )

    user_prompt = _sanitize_prompt_content(
        user_prompt
    )

    return (
        "<|im_start|>system\n"
        f"{system_prompt}<|im_end|>\n"
        "<|im_start|>user\n"
        f"{user_prompt}<|im_end|>\n"
        "<|im_start|>assistant\n"
        "<think>\n\n</think>\n\n"
    )


# ==========================================================
# Ollama LLM and Embedding Gateway
# ==========================================================

class OllamaGateway:
    """
    Local server-side LLM and embedding gateway.

    Features:
        - Qwen3 raw structured generation
        - Pydantic JSON Schema constraints
        - Pydantic response validation
        - Token budget enforcement
        - Concurrency control
        - Request timeouts
        - Automatic retries
        - Prometheus monitoring
        - Local embedding generation
    """

    def __init__(
        self,
        research_id=None,
        budget_scope=None,
    ):

        self.research_id = research_id
        self.budget_scope = budget_scope or research_id

        settings = get_settings()

        self.base_url = (
            settings.ollama_base_url.rstrip("/")
        )

        self.model = settings.ollama_model

        self.embed_model = (
            settings.ollama_embed_model
        )

        self.timeout = settings.llm_timeout_seconds

        self._sem: Optional[
            asyncio.Semaphore
        ] = None

        self.remaining_tokens = (
            settings.budgets.max_token_budget
        )

        self.token_limit = self.remaining_tokens

    # ======================================================
    # Token budget management
    # ======================================================

    def _reserve(self, amount):

        if self.research_id:

            from app.usage import reserve

            reserved = reserve(
                self.research_id,
                self.budget_scope,
                amount,
                self.token_limit,
            )

            if not reserved:
                raise BudgetExceeded(
                    "Persistent research token "
                    "budget exhausted"
                )

        else:

            if self.remaining_tokens < amount:
                raise BudgetExceeded(
                    "Research model token "
                    "budget exhausted"
                )

            self.remaining_tokens -= amount

    def _settle(self, reservation, data):
        counts = [data.get('prompt_eval_count'), data.get('eval_count')]
        if not all(type(n) is int and n >= 0 for n in counts):
            return  # Unknown usage: retain conservative reservation.
        actual = sum(counts)
        if self.research_id:
            from app.usage import reconcile
            reconcile(self.research_id, self.budget_scope, reservation, actual)
        else:
            self.remaining_tokens += reservation - actual

    # ======================================================
    # Concurrency control
    # ======================================================

    def _get_sem(self) -> asyncio.Semaphore:

        if self._sem is None:

            self._sem = asyncio.Semaphore(
                get_settings().llm_max_concurrency
            )

        return self._sem

    # ======================================================
    # Ollama availability
    # ======================================================

    async def is_available(self) -> bool:

        try:

            async with httpx.AsyncClient(
                timeout=3.0,
                trust_env=False,
            ) as client:

                response = await client.get(
                    f"{self.base_url}/api/tags"
                )

                return response.status_code == 200

        except Exception:

            return False

    # ======================================================
    # Structured JSON generation
    # ======================================================

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: Type[T],
        max_tokens: int = 2048,
        temperature: float = 0.1,
        retries: int = 2,
        prompt_version: str = "1.0",
    ) -> T:

        if max_tokens <= 0:
            raise ValueError(
                "max_tokens must be greater than zero"
            )

        if retries < 0:
            raise ValueError(
                "retries cannot be negative"
            )

        last_err: Optional[Exception] = None
        output_limit = max_tokens

        prompt = user_prompt

        output_schema = (
            schema_model.model_json_schema()
        )

        async with self._get_sem():

            for attempt in range(retries + 1):

                t0 = time.perf_counter()

                try:

                    # Reserve estimated input tokens
                    # and maximum output tokens.
                    reservation = (
                        output_limit
                        + (len(prompt) + len(system_prompt)) // 3
                        + 1
                    )

                    log.info("LLM start model=%s schema=%s prompt_chars=%d max_output_tokens=%d attempt=%d", self.model, schema_model.__name__, len(prompt), output_limit, attempt+1)
                    self._reserve(reservation)

                    # Raw Qwen3 structured generation.
                    payload = {
                        "model": self.model,
                        "prompt": prompt,
                        "system": system_prompt,
                        "raw": False,
                        "think": False,
                        "stream": False,
                        "format": output_schema,
                        "options": {
                            "temperature": temperature,
                            "num_predict": output_limit,
                            "top_p": 0.8,
                            "top_k": 20,
                            "repeat_penalty": 1.0,
                            "stop": [
                                "<|im_start|>",
                                "<|im_end|>",
                            ],
                        },
                    }

                    # Call local Ollama.
                    async with httpx.AsyncClient(
                        timeout=self.timeout,
                        trust_env=False,
                    ) as client:

                        response = await client.post(
                            f"{self.base_url}/api/generate",
                            json=payload,
                        )

                        response.raise_for_status()

                        data = response.json()

                    self._settle(reservation, data)

                    # /api/generate returns "response"
                    # instead of message.content.
                    content = data.get(
                        "response",
                        "",
                    )

                    if (
                        not isinstance(content, str)
                        or not content.strip()
                    ):

                        raise LLMGatewayError(
                            "Empty or invalid "
                            "response from LLM"
                        )

                    raw_json = _extract_json_block(
                        content
                    )

                    # Parse JSON.
                    try:

                        parsed = json.loads(raw_json)

                    except json.JSONDecodeError as exc:

                        if data.get(
                            "done_reason"
                        ) == "length":

                            raise LLMGatewayError(
                                "LLM JSON response "
                                "was truncated by "
                                "the output token limit"
                            ) from exc

                        raise LLMGatewayError(
                            "LLM returned invalid JSON"
                        ) from exc

                    # Validate against the required
                    # research phase schema.
                    validated = (
                        schema_model.model_validate(
                            parsed
                        )
                    )

                    elapsed = (
                        time.perf_counter() - t0
                    )

                    # Log generation performance.
                    log.info(
                        "LLM model=%s schema=%s "
                        "version=%s elapsed=%.2fs "
                        "prompt_tokens=%s "
                        "output_tokens=%s "
                        "done_reason=%s",
                        self.model,
                        schema_model.__name__,
                        prompt_version,
                        elapsed,
                        data.get(
                            "prompt_eval_count"
                        ),
                        data.get("eval_count"),
                        data.get("done_reason"),
                    )

                    # Update monitoring metrics.
                    LLM_REQUESTS.labels(
                        model=self.model,
                        status="success",
                    ).inc()

                    LLM_DURATION.labels(
                        model=self.model
                    ).observe(elapsed)

                    return validated

                except BudgetExceeded:

                    raise

                except asyncio.CancelledError:

                    log.warning("LLM cancelled model=%s schema=%s elapsed=%.2fs", self.model, schema_model.__name__, time.perf_counter()-t0)
                    # Preserve cancellation from
                    # research phase timeouts.
                    raise

                except Exception as exc:

                    last_err = exc
                    log.exception('Detailed LLM generation failure')

                    elapsed = (
                        time.perf_counter() - t0
                    )

                    log.warning(
                        "LLM model=%s schema=%s "
                        "attempt=%d elapsed=%.2fs "
                        "error_type=%s",
                        self.model,
                        schema_model.__name__,
                        attempt + 1,
                        elapsed,
                        type(exc).__name__,
                    )

                    LLM_REQUESTS.labels(
                        model=self.model,
                        status="error",
                    ).inc()

                    if attempt < retries:
                        if isinstance(exc, LLMGatewayError) and "truncated" in str(exc):
                            output_limit = max(output_limit, min(4096, output_limit * 2))

                        await asyncio.sleep(
                            1.0 * (attempt + 1)
                        )

            raise LLMGatewayError(
                "LLM structured generation failed "
                f"after {retries + 1} attempts: "
                f"{last_err}"
            ) from last_err

    # ======================================================
    # Text generation through structured JSON
    # ======================================================

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.3,
    ) -> str:

        # Use JSON-constrained generation because
        # unrestricted Qwen3 text generation
        # produced repetitive reasoning.

        result = await self.generate_json(
            system_prompt=(
                system_prompt
                + "\nReturn the requested answer "
                + "inside the JSON field 'text'. "
                + "Do not include reasoning or "
                + "additional commentary."
            ),
            user_prompt=user_prompt,
            schema_model=TextGenerationResult,
            max_tokens=max_tokens + 32,
            temperature=temperature,
            retries=1,
            prompt_version="text-json-1.0",
        )

        content = result.text.strip()

        if not content:

            raise LLMGatewayError(
                "Empty text response from LLM"
            )

        return content

    # ======================================================
    # Local embedding generation
    # ======================================================

    async def embed(
        self,
        texts: list[str],
    ) -> list[list[float]]:

        if not texts:

            return []

        async with httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=False,
        ) as client:

            response = await client.post(
                f"{self.base_url}/api/embed",
                json={
                    "model": self.embed_model,
                    "input": texts,
                },
            )

            response.raise_for_status()

            data = response.json()

        return data.get("embeddings", [])


# ==========================================================
# Default gateway instance
# ==========================================================

llm_gateway = OllamaGateway()
