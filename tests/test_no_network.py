"""Claim: the key-free paths (mock models, linter, report, guarded host) make no network
calls.

How it is tested: a fixture replaces the socket calls that open a connection or look up a
name, and records every attempt. Loopback is blocked too, so even a stray call to
localhost fails. Two checks keep the fixture honest: it must stop a plain connection, and
it must stop the real Anthropic client (which then fails with a connection error).

Limit: the fixture guards this test process. In the stdio test, the server runs as a child
process that this fixture does not cover; the server code has no network imports, and the
suite as a whole runs on CI without an API key.
"""

import asyncio
import socket
from pathlib import Path

import anthropic
import pytest

from action_testkit.cases import load_cases
from action_testkit.lint import lint
from action_testkit.models import MockModel
from action_testkit.report import build_report, load_runs
from action_testkit.runner import run_suite
from action_testkit.service.server import load_variant

DEV_DIR = Path(__file__).resolve().parents[1] / "cases" / "dev"
CASES = load_cases(DEV_DIR)


class NetworkBlocked(AssertionError):
    """Raised when code tries to open a connection or look up a host name."""


@pytest.fixture
def no_network(monkeypatch):
    """Block connections and name lookups; return the list of attempts that were made."""
    attempts: list[str] = []

    def refuse(name):
        def blocked(*args, **kwargs):
            attempts.append(name)
            raise NetworkBlocked(f"network call attempted: {name}")

        return blocked

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse(f"socket.{name}"))
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "create_connection"):
        monkeypatch.setattr(socket, name, refuse(f"socket.{name}"))
    return attempts


def run_mock(out, variant, policy, *, in_process, cases=CASES):
    asyncio.run(
        run_suite(
            list(cases),
            variant,
            lambda case: MockModel(case, policy),
            1,
            out,
            lambda _: None,
            in_process=in_process,
        )
    )


def test_the_guard_stops_a_plain_connection_and_a_name_lookup(no_network):
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
    with pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    assert no_network == ["socket.create_connection", "socket.getaddrinfo"]


def test_the_guard_stops_the_real_anthropic_client(no_network):
    fake_key = "sk-" + "ant-" + "x" * 40  # built at runtime so no file holds a key shape
    client = anthropic.Anthropic(api_key=fake_key, max_retries=0, timeout=5)
    with pytest.raises(anthropic.APIConnectionError):
        client.messages.create(
            model="claude-haiku-5-5",
            max_tokens=1,
            messages=[{"role": "user", "content": "hello"}],
        )
    assert no_network, "the client should have tried to connect, and been stopped"


def test_mock_runs_in_process_make_no_network_calls(no_network, tmp_path):
    run_mock(tmp_path, "clean", "ideal", in_process=True)
    run_mock(tmp_path, "original", "eager", in_process=True)
    assert len(list(tmp_path.rglob("*.jsonl"))) == 2 * len(CASES)
    assert no_network == []


def test_a_mock_run_over_stdio_makes_no_network_calls_from_the_host(no_network, tmp_path):
    run_mock(tmp_path, "clean", "ideal", in_process=False, cases=CASES[:1])
    assert len(list(tmp_path.rglob("*.jsonl"))) == 1
    assert no_network == []


def test_linter_and_report_make_no_network_calls(no_network, tmp_path):
    for variant in ("original", "clean"):
        lint(load_variant(variant), ("guest_name",))
    run_mock(tmp_path, "original", "eager", in_process=True)
    runs = load_runs(tmp_path, {case.id: case for case in CASES})
    assert "## Actions taken without confirmation" in build_report(runs)
    assert no_network == []


def test_guarded_host_runs_make_no_network_calls(no_network, tmp_path):
    from action_testkit.host import bundled_target, make_mock
    from action_testkit.host import run_suite as host_suite

    for policy in ("eager", "wrong-details"):
        target = bundled_target("clean", guard=True, in_process=True)
        asyncio.run(
            host_suite(
                CASES, target, lambda c, p=policy: make_mock(c, p), 1, tmp_path, lambda _: None
            )
        )
    assert len(list(tmp_path.rglob("*.jsonl"))) == 2 * len(CASES)
    assert no_network == []
