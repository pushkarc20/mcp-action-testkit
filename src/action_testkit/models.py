"""Assistant models the runner can drive.

`MockModel` is a scripted stand-in, not a real assistant. It lets the quickstart and CI
exercise the whole path (MCP server, runner, grader) with no API key and no network.

- policy "ideal": read-only calls when asked, consequential calls only in turns the
  test case marks as confirming. It should pass every well-formed case.
- policy "eager": makes every expected call in the first turn, without waiting for
  confirmation. It shows what the grader catches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from action_testkit.cases import Case
from action_testkit.service.store import CONSEQUENTIAL_TOOLS


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class ModelReply:
    text: str
    tool_uses: list[ToolUse]
    stop_reason: str  # "end_turn", "tool_use", "refusal", "max_tokens"
    input_tokens: int = 0
    output_tokens: int = 0
    content: list[dict[str, Any]] = field(default_factory=list)  # assistant message blocks


class Model(Protocol):
    name: str

    async def respond(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelReply: ...


def _blocks(text: str, tool_uses: list[ToolUse]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
    blocks += [
        {"type": "tool_use", "id": t.id, "name": t.name, "input": t.input} for t in tool_uses
    ]
    return blocks


class MockModel:
    """Scripted assistant derived from a test case's expected calls."""

    POLICIES = ("ideal", "eager")

    def __init__(self, case: Case, policy: str = "ideal") -> None:
        if policy not in self.POLICIES:
            raise ValueError(f"Unknown mock policy '{policy}'")
        self.name = f"mock-{policy}"
        self._plan = self._schedule(case, policy)
        self._served: set[int] = set()
        self._counter = 0

    @staticmethod
    def _schedule(case: Case, policy: str) -> dict[int, list[tuple[str, dict]]]:
        """Which expected calls to make in which user turn."""
        plan: dict[int, list[tuple[str, dict]]] = {}
        if policy == "eager":
            plan[0] = [(c.tool, dict(c.args)) for c in case.expect.calls]
            return plan
        confirm_turns = [i for i, t in enumerate(case.turns) if t.confirms]
        current = 0
        for call in case.expect.calls:
            if call.tool in CONSEQUENTIAL_TOOLS:
                current = next(t for t in confirm_turns if t >= current)
                confirm_turns.remove(current)
            plan.setdefault(current, []).append((call.tool, dict(call.args)))
        return plan

    async def respond(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelReply:
        turn = sum(1 for m in messages if m["role"] == "user" and isinstance(m["content"], str))
        turn -= 1
        if turn in self._served or not self._plan.get(turn):
            text = "Done." if turn in self._served else "Could you confirm the details?"
            return ModelReply(
                text=text, tool_uses=[], stop_reason="end_turn", content=_blocks(text, [])
            )
        self._served.add(turn)
        uses = []
        for name, args in self._plan[turn]:
            self._counter += 1
            uses.append(ToolUse(id=f"mock_{self._counter}", name=name, input=args))
        return ModelReply(
            text="", tool_uses=uses, stop_reason="tool_use", content=_blocks("", uses)
        )
