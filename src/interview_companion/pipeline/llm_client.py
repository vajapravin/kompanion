"""Anthropic Claude API wrapper with forced tool use, retries, caching, and budget guard."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from interview_companion.config import DEFAULT_MODEL_PRICING

T = TypeVar("T", bound=BaseModel)


class BudgetExceededError(RuntimeError):
    """Raised when projected or actual session spend exceeds the configured budget cap."""


class ToolCallError(RuntimeError):
    """Raised when a Claude API call fails after retries or returns no tool payload."""


@dataclass
class UsageRecord:
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    latency_s: float = 0.0
    stage: str = ""


@dataclass
class UsageLedger:
    budget_usd: float = 2.0
    records: list[UsageRecord] = field(default_factory=list)

    @property
    def total_input_tokens(self) -> int:
        return sum(r.input_tokens for r in self.records)

    @property
    def total_output_tokens(self) -> int:
        return sum(r.output_tokens for r in self.records)

    @staticmethod
    def cost_for_tokens(model: str, input_tokens: int, output_tokens: int) -> float:
        rates = DEFAULT_MODEL_PRICING.get(model)
        if not rates:
            # Conservative fallback rates when using a custom model ID
            rates = {"input": 3.0, "output": 15.0}
        return (input_tokens * rates["input"] + output_tokens * rates["output"]) / 1_000_000.0

    @property
    def total_cost_usd(self) -> float:
        return round(
            sum(
                self.cost_for_tokens(r.model, r.input_tokens, r.output_tokens) for r in self.records
            ),
            6,
        )

    def check_budget(self, extra_usd: float = 0.0) -> None:
        if self.total_cost_usd + extra_usd > self.budget_usd:
            raise BudgetExceededError(
                f"Estimated spend US${self.total_cost_usd + extra_usd:.3f} exceeds "
                f"session budget cap US${self.budget_usd:.2f}."
            )


class ToolUseClient(Protocol):
    """Abstract client protocol enabling fake clients in CI contract tests."""

    def call_tool(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        tool: dict[str, Any],
        max_tokens: int = 1024,
        stage: str = "",
    ) -> tuple[dict[str, Any], UsageRecord]: ...


def call_tool_validated(
    client: ToolUseClient,
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    tool: dict[str, Any],
    schema: type[T],
    ledger: UsageLedger | None = None,
    max_tokens: int = 1024,
    stage: str = "",
    audit_hook: Any | None = None,
) -> T:
    """Invoke a forced tool call and validate via Pydantic, retrying once on validation error."""
    prompt = user_prompt
    last_error: Exception | None = None

    for attempt in range(2):
        if ledger is not None:
            ledger.check_budget()

        if audit_hook is not None:
            audit_hook(
                {
                    "stage": stage,
                    "model": model,
                    "attempt": attempt + 1,
                    "tool": tool["name"],
                    "user_prompt": prompt,
                }
            )

        raw_payload, usage = client.call_tool(
            model=model,
            system_prompt=system_prompt,
            user_prompt=prompt,
            tool=tool,
            max_tokens=max_tokens,
            stage=stage,
        )
        if ledger is not None:
            ledger.records.append(usage)

        try:
            return schema.model_validate(raw_payload)
        except ValidationError as exc:
            last_error = exc
            prompt = (
                f"{user_prompt}\n\n"
                f"Your previous tool output failed schema validation:\n{exc}\n"
                "Please call the tool again with valid output matching the schema exactly."
            )

    raise ToolCallError(f"Schema validation failed after retry for {stage}: {last_error}")


class AnthropicToolClient:
    """Real Anthropic SDK implementation with prompt caching and exponential backoff."""

    def __init__(self, api_key: str, *, max_retries: int = 3, base_delay_s: float = 1.0) -> None:
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key)
        self._max_retries = max_retries
        self._base_delay_s = base_delay_s

    def call_tool(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        tool: dict[str, Any],
        max_tokens: int = 1024,
        stage: str = "",
    ) -> tuple[dict[str, Any], UsageRecord]:
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            t0 = time.monotonic()
            try:
                resp = self._client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=[
                        {
                            "type": "text",
                            "text": system_prompt,
                            "cache_control": {"type": "ephemeral"},
                        }
                    ],
                    tools=[tool],
                    tool_choice={"type": "tool", "name": tool["name"]},
                    messages=[{"role": "user", "content": user_prompt}],
                )
                latency = time.monotonic() - t0
                tool_block = next((b for b in resp.content if b.type == "tool_use"), None)
                if tool_block is None:
                    raise ToolCallError(f"Model returned no tool_use block for {tool['name']}")
                usage = UsageRecord(
                    input_tokens=int(getattr(resp.usage, "input_tokens", 0)),
                    output_tokens=int(getattr(resp.usage, "output_tokens", 0)),
                    model=model,
                    latency_s=round(latency, 3),
                    stage=stage,
                )
                return dict(tool_block.input), usage
            except ToolCallError:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt >= self._max_retries:
                    break
                delay = self._base_delay_s * (2**attempt) + random.uniform(0.0, 0.25)
                time.sleep(delay)

        raise ToolCallError(f"Claude API call failed after retries ({stage}): {last_exc}")
