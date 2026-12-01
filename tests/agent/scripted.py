"""A scripted stand-in for a model: it replays fixed steps and answers nothing itself.

This is not a model and does not read the prompt. Each model call consumes one scripted turn, and
a turn is a list of steps: say(text), call(tool, **args), decide(**fields) or guardrail_stop(...).
It records the tool names and the tool_choice every request carried, so tests can assert on what
the agent loop sent. When the turns run out it raises AssertionError, so a test never loops.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from strands.models.model import Model

DECISION_TOOL = "Decision"
_instances = itertools.count(1)


@dataclass(frozen=True)
class Say:
    text: str


@dataclass(frozen=True)
class Call:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class GuardrailStop:
    trace: dict[str, Any] | None
    text: str


Step = Say | Call | GuardrailStop


def say(text: str) -> Say:
    """Plain assistant text."""
    return Say(text)


def call(tool: str, **args: Any) -> Call:
    """A tool call; the arguments are sent exactly as given, wrong or forged ones included.

    A value may be a zero-argument callable: it is evaluated when the call is streamed, for ids
    that only exist after an earlier step of the test (a pending action id, for example).
    """
    return Call(tool, args)


def decide(**fields: Any) -> Call:
    """The structured-output call: a tool use named Decision carrying the decision fields."""
    return Call(DECISION_TOOL, fields)


def guardrail_stop(
    trace: dict[str, Any] | None = None, text: str = "Modisa cannot share that."
) -> GuardrailStop:
    """A guardrail intervention: stop reason guardrail_intervened, the trace in the metadata."""
    return GuardrailStop(trace, text)


@dataclass(frozen=True)
class Request:
    """What one model call received."""

    tool_names: tuple[str, ...]
    tool_choice: dict[str, Any] | None


@dataclass
class ScriptedModel(Model):
    """Replays scripted turns. A scripted stand-in, not a model."""

    turns: Sequence[Sequence[Step]]
    requests: list[Request] = field(default_factory=list)
    _ids: int = 0
    _instance: int = field(default_factory=lambda: next(_instances))

    def update_config(self, **model_config: Any) -> None:
        return None

    def get_config(self) -> dict[str, Any]:
        return {"model_id": "scripted-stand-in"}

    def structured_output(
        self,
        output_model: type[BaseModel],
        prompt: Any,
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[dict[str, Any]]:
        raise AssertionError(
            "scripted stand-in: the agent loop asks for structured output through the "
            "Decision tool, never through this method"
        )

    def _next_id(self) -> str:
        self._ids += 1
        return f"scripted-{self._instance}-use-{self._ids}"

    async def stream(  # type: ignore[override]
        self,
        messages: Any,
        tool_specs: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        names = tuple(spec["name"] for spec in tool_specs or [])
        self.requests.append(Request(names, kwargs.get("tool_choice")))
        index = len(self.requests) - 1
        if index >= len(self.turns):
            raise AssertionError("scripted stand-in ran out of turns")
        steps = self.turns[index]

        yield {"messageStart": {"role": "assistant"}}
        stop_reason = "end_turn"
        for step in steps:
            if isinstance(step, GuardrailStop):
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": step.text}}}
                yield {"contentBlockStop": {}}
                yield {"messageStop": {"stopReason": "guardrail_intervened"}}
                metadata: dict[str, Any] = {
                    "usage": {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
                    "metrics": {"latencyMs": 0},
                }
                if step.trace is not None:
                    metadata["trace"] = step.trace
                yield {"metadata": metadata}
                yield {"redactContent": {"redactUserContentMessage": "[User input redacted.]"}}
                return
            if isinstance(step, Say):
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": step.text}}}
                yield {"contentBlockStop": {}}
            else:
                stop_reason = "tool_use"
                start = {"toolUse": {"toolUseId": self._next_id(), "name": step.tool}}
                yield {"contentBlockStart": {"start": start}}
                args = {k: v() if callable(v) else v for k, v in step.args.items()}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(args)}}}}
                yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": stop_reason}}
        usage = {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
        yield {"metadata": {"usage": usage, "metrics": {"latencyMs": 0}}}
