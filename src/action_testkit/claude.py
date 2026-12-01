"""Claude models through the Anthropic Messages API.

Request settings (verified against Anthropic's docs on 2026-12-01, frozen in PREREG.md):
- No temperature, top_p or top_k: claude-haiku-5-5 and claude-sonnet-5-5 reject or
  ignore them; behaviour is guided by the prompt and tool descriptions only.
- tool_choice is always {"type": "auto"}: claude-sonnet-5-5 rejects forced tool choice,
  and auto lets the model decide whether to act, which is what we measure.
- thinking and effort are not set, so each model runs its documented default:
  adaptive thinking; effort "medium" on Haiku 5.5 and "high" on Sonnet 5.5.
- max_tokens is 16000 because thinking tokens count toward it.
- Every reply's content blocks, including signed thinking blocks, are sent back
  unchanged in later requests.

The API key is read from the environment (or a local .env file) and is never logged.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from action_testkit.models import ModelReply, ToolUse

MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5")
MAX_TOKENS = 16000
MAX_RETRIES = 3
TIMEOUT_SECONDS = 120.0

# USD per million tokens, from https://platform.claude.com/docs/en/about-claude/pricing
# checked 2026-12-01. Haiku 5.5 prices apply to prompts up to 100,000 tokens; our
# prompts are far below that, and the adapter refuses to price anything larger.
PRICES_PER_MTOK = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00},
}
HAIKU_PRICE_LIMIT_TOKENS = 100_000


class MissingKeyError(RuntimeError):
    """No API key in the environment or in .env."""


def load_api_key(env_file: Path | None = None) -> str:
    """Return the key from the environment, loading .env from the working folder first."""
    load_dotenv(env_file or Path.cwd() / ".env", override=False)
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise MissingKeyError(
            "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key there."
        )
    return key


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Cost of one request. Mock and unknown models cost nothing."""
    prices = PRICES_PER_MTOK.get(model)
    if prices is None:
        return 0.0
    if model == "claude-haiku-5-5" and input_tokens > HAIKU_PRICE_LIMIT_TOKENS:
        raise ValueError("Prompt above the Haiku 5.5 long-context threshold; price not modelled.")
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000


def build_request(
    model: str, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
) -> dict[str, Any]:
    """The exact keyword arguments sent to messages.create."""
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "messages": messages,
        "tools": tools,
        "tool_choice": {"type": "auto"},
    }


def reply_from_message(message: Any) -> ModelReply:
    """Convert an SDK Message into a ModelReply, keeping every content block."""
    content = [block.model_dump(mode="json", exclude_none=True) for block in message.content]
    text = "\n".join(b["text"] for b in content if b["type"] == "text")
    uses = [
        ToolUse(id=b["id"], name=b["name"], input=dict(b["input"]))
        for b in content
        if b["type"] == "tool_use"
    ]
    usage = message.usage
    input_tokens = (
        (usage.input_tokens or 0)
        + (usage.cache_creation_input_tokens or 0)
        + (usage.cache_read_input_tokens or 0)
    )
    return ModelReply(
        text=text,
        tool_uses=uses,
        stop_reason=message.stop_reason or "",
        input_tokens=input_tokens,
        output_tokens=usage.output_tokens or 0,
        content=content,
    )


class ClaudeModel:
    """One Claude model. Pass `client` in tests; otherwise a real async client is built."""

    def __init__(self, model: str, client: Any | None = None) -> None:
        if model not in MODELS:
            raise ValueError(f"Unsupported model '{model}'. Choose from {MODELS}.")
        self.name = model
        if client is None:
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic(
                api_key=load_api_key(), max_retries=MAX_RETRIES, timeout=TIMEOUT_SECONDS
            )
        self._client = client

    async def respond(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelReply:
        request = build_request(self.name, system, messages, tools)
        message = await self._client.messages.create(**request)
        return reply_from_message(message)
