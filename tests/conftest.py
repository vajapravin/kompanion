"""Shared pytest fixtures: fake Claude client and synthetic Excel workbooks."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from openpyxl.worksheet.datavalidation import DataValidation

from interview_companion.pipeline.llm_client import UsageRecord


class FakeToolClient:
    """Deterministic fake ToolUseClient for CI contract & pipeline tests."""

    def __init__(
        self,
        handler: Callable[[str, str, dict[str, Any], str], dict[str, Any]] | list[dict[str, Any]],
    ) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []
        self._idx = 0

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
        self.calls.append(
            {
                "model": model,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "tool": tool["name"],
                "stage": stage,
            }
        )
        if isinstance(self._handler, list):
            payload = self._handler[self._idx]
            self._idx += 1
        else:
            payload = self._handler(model, user_prompt, tool, stage)
        usage = UsageRecord(
            input_tokens=200, output_tokens=80, model=model, latency_s=0.05, stage=stage
        )
        return payload, usage


def build_flat_workbook(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Interview"
    ws.append(
        [
            "Q#",
            "Section",
            "Topic",
            "Question",
            "Key points for a good answer",
            "Suggested time (min)",
            "Score (1-5)",
            "Answer notes",
            "Feedback / follow-up",
        ]
    )
    ws.append(
        [
            1,
            "Introduction",
            "Background",
            "Walk me through one AI/ML project you led end to end.",
            "situation; task; action; measurable result",
            2,
            None,
            None,
            None,
        ]
    )
    ws.append(
        [
            28,
            "Intermediate",
            "KV cache",
            "What is the KV cache and why does it matter for LLM inference?",
            "stores keys and values of past tokens; memory grows with context and batch; GQA or PagedAttention",
            3,
            None,
            None,
            None,
        ]
    )
    ws.append(
        [
            29,
            "Challenging",
            "Speculative decoding",
            "Explain speculative decoding and why it preserves output distribution.",
            "draft and target model; rejection sampling",
            4,
            None,
            None,
            None,
        ]
    )

    dv = DataValidation(type="whole", operator="between", formula1="1", formula2="5")
    ws.add_data_validation(dv)
    dv.add("G2:G10")

    ws_summary = wb.create_sheet("Summary")
    ws_summary["A1"] = "Average"
    ws_summary["B1"] = "=AVERAGE(Interview!G2:G4)"
    wb.save(path)
    return path


def build_grouped_workbook(path: Path) -> Path:
    """Mirror the actual layout of `AIML Mock Interview Question Bank.xlsx`."""
    wb = openpyxl.Workbook()
    ws_plan = wb.active
    ws_plan.title = "Planning"
    ws_plan["A1"] = "What covered in interview."

    ws = wb.create_sheet("Anthropic Interview")
    ws.append(["Introduction", None, None])
    ws.append([1.0, "Pravin", "Please introduce yourself in about two minutes."])
    ws.append([None, None, None])
    ws.append(["Beginner", None, None])
    ws.append([1.0, "Pravin", "Explain the bias-variance trade-off and overfitting."])
    ws.append([None, None, None])
    ws.append(["Intermediate", None, None])
    ws.append([6.0, "Pravin", "What is the KV cache and why does it matter for LLM inference?"])

    ws_other = wb.create_sheet("OpenAI Interview")
    ws_other.append(["Introduction", "Created by", "Question"])
    ws_other.append([1, "Pravin", None])
    wb.save(path)
    return path


@pytest.fixture
def flat_workbook(tmp_path: Path) -> Path:
    return build_flat_workbook(tmp_path / "flat_qbank.xlsx")


@pytest.fixture
def grouped_workbook(tmp_path: Path) -> Path:
    return build_grouped_workbook(tmp_path / "grouped_qbank.xlsx")
