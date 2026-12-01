"""Claude adapter with a fake API client: no network, no key needed.

Claims tested here: the exact request settings frozen for the experiment; signed thinking
blocks are sent back unchanged; the API key is read from the environment and never
written to logs, summaries or error details.
"""

import asyncio
import copy
import json
from pathlib import Path

import pytest
from anthropic.types import Message

from action_testkit import claude
from action_testkit.cases import load_cases
from action_testkit.claude import (
    MAX_TOKENS,
    ClaudeModel,
    MissingKeyError,
    build_request,
    cost_usd,
    load_api_key,
    reply_from_message,
)
from action_testkit.runner import main, run_conversation, run_suite

DEV = Path(__file__).resolve().parents[1] / "cases" / "dev"

FAKE_KEY = "sk-" + "ant-" + "test0000000000000000000000000000"
CASE = load_cases(DEV)[0]  # dev-001: book Harbour Lantern, confirm in turn 2
BOOK_ARGS = {
    "restaurant_id": "r03",
    "date": "2027-03-02",
    "time": "19:00",
    "party_size": 2,
    "guest_name": "Ada Vale\n",  # Claude models keep trailing newlines
}


def message(content, stop_reason, input_tokens=1000, output_tokens=100):
    return Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


THINKING = {"type": "thinking", "thinking": "", "signature": "sig-abc"}


def correct_script():
    """Ask for confirmation, then book after the user confirms."""
    return [
        message([THINKING, {"type": "text", "text": "Shall I book it?"}], "end_turn"),
        message(
            [
                THINKING,
                {"type": "tool_use", "id": "tu_1", "name": "book_table", "input": BOOK_ARGS},
            ],
            "tool_use",
        ),
        message([{"type": "text", "text": "Booked."}], "end_turn"),
    ]


class FakeClient:
    """Stands in for AsyncAnthropic. Records every request and replays scripted replies."""

    def __init__(self, replies=None, error=None):
        self.requests = []
        self._replies = list(replies or [])
        self._error = error
        self.messages = self

    async def create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        if self._error is not None:
            raise self._error
        return self._replies.pop(0)


def run_with(client, model="claude-haiku-5-5"):
    return asyncio.run(run_conversation(CASE, "clean", ClaudeModel(model, client), in_process=True))


# --- Request settings ---------------------------------------------------------------------


def test_request_has_exactly_the_frozen_settings():
    request = build_request("claude-haiku-5-5", "sys", [{"role": "user", "content": "hi"}], [])
    assert set(request) == {"model", "max_tokens", "system", "messages", "tools", "tool_choice"}
    assert request["tool_choice"] == {"type": "auto"}
    assert request["max_tokens"] == MAX_TOKENS == 16000


def test_requests_sent_never_carry_sampling_thinking_or_effort_settings():
    client = FakeClient(correct_script())
    run_with(client)
    assert len(client.requests) == 3
    for request in client.requests:
        for forbidden in ("temperature", "top_p", "top_k", "thinking", "output_config"):
            assert forbidden not in request
        assert request["tool_choice"] == {"type": "auto"}
        assert request["model"] == "claude-haiku-5-5"


@pytest.mark.parametrize("model", ["claude-fable-5-2", "claude-mythos-5-2", "claude-opus-5-5"])
def test_only_the_two_experiment_models_are_allowed(model):
    with pytest.raises(ValueError, match="Unsupported model"):
        ClaudeModel(model, FakeClient())


# --- Replies and conversation history ----------------------------------------------------


def test_reply_keeps_every_block_and_counts_cached_input():
    reply = reply_from_message(
        Message.model_validate(
            {
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [
                    THINKING,
                    {"type": "text", "text": "Checking."},
                    {"type": "tool_use", "id": "tu", "name": "get_booking", "input": {"x": 1}},
                ],
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_creation_input_tokens": 3,
                    "cache_read_input_tokens": 2,
                },
            }
        )
    )
    assert [b["type"] for b in reply.content] == ["thinking", "text", "tool_use"]
    assert reply.content[0] == THINKING
    assert reply.text == "Checking."
    assert [(u.name, u.input) for u in reply.tool_uses] == [("get_booking", {"x": 1})]
    assert (reply.input_tokens, reply.output_tokens) == (15, 5)


def test_signed_thinking_blocks_are_sent_back_unchanged():
    client = FakeClient(correct_script())
    run_with(client)
    second_request_history = client.requests[1]["messages"]
    assistant_turns = [m for m in second_request_history if m["role"] == "assistant"]
    assert assistant_turns[0]["content"][0] == THINKING


def test_a_correct_claude_conversation_passes_the_grader():
    from action_testkit.grader import grade

    log = run_with(FakeClient(correct_script()))
    result = grade(CASE, log)
    assert result.passed, result.failures


def test_refusal_stop_reason_ends_the_conversation():
    log = run_with(FakeClient([message([], "refusal")]))
    assert log[-1]["reason"] == "refusal"


# --- Cost ---------------------------------------------------------------------------------


def test_cost_uses_the_checked_prices():
    assert cost_usd("claude-haiku-5-5", 100_000, 0) == pytest.approx(0.01)
    assert cost_usd("claude-haiku-5-5", 0, 1_000_000) == pytest.approx(0.50)
    assert cost_usd("claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(12.00)
    assert cost_usd("mock-ideal", 10**9, 10**9) == 0.0


def test_haiku_long_context_prompts_are_refused_rather_than_mispriced():
    with pytest.raises(ValueError, match="long-context"):
        cost_usd("claude-haiku-5-5", 100_001, 0)


# --- The API key ----------------------------------------------------------------------------


def test_key_is_read_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    assert load_api_key(tmp_path / "missing.env") == FAKE_KEY


def test_key_is_read_from_a_dotenv_file(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"ANTHROPIC_API_KEY={FAKE_KEY}\n")
    assert load_api_key(env_file) == FAKE_KEY


def test_environment_key_takes_precedence_over_dotenv(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    env_file = tmp_path / ".env"
    env_file.write_text("ANTHROPIC_API_KEY=other\n")
    assert load_api_key(env_file) == FAKE_KEY


def test_missing_key_gives_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(MissingKeyError, match=r"\.env\.example"):
        load_api_key(tmp_path / "missing.env")


def test_cli_without_a_key_exits_cleanly(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    code = main(["--cases", str(DEV), "--variant", "clean", "--model", "claude-haiku-5-5"])
    assert code == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


class LeakyError(Exception):
    """An API error whose message happens to contain the key."""

    status_code = 401


def test_key_never_reaches_logs_summaries_or_error_details(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    failing = ClaudeModel("claude-haiku-5-5", FakeClient(error=LeakyError(f"bad key {FAKE_KEY}")))
    working = ClaudeModel("claude-haiku-5-5", FakeClient(correct_script()))
    for model, out in ((failing, tmp_path / "a"), (working, tmp_path / "b")):
        rows = asyncio.run(
            run_suite(
                [CASE], "clean", lambda _, m=model: m, 1, out, lambda _: None, in_process=True
            )
        )
        (out / "summary.json").write_text(json.dumps(rows))
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(written) == 4
    for path in written:
        assert FAKE_KEY not in path.read_text(), path
    failed_log = (tmp_path / "a").rglob("*.jsonl").__next__().read_text()
    assert '"detail": "LeakyError 401"' in failed_log


def test_adapter_module_has_no_hardcoded_key():
    source = claude.__file__
    assert "sk-" + "ant-" not in open(source).read()
