"""Integration boundaries assembled from Weeks 2–7."""

import asyncio
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from mcp.client import Client

from app import agent, agents, memory, search, tools
from labs.week06.tests.test_authorization import call, check_denied, value


def test_plan_limits_actions_to_registered_tools():
    valid = agents.Plan(goal="Find a form", steps=["search_services", "answer"])
    assert agents.validate_plan(valid) == (True, [])
    for steps in ([], ["search_services"], ["unknown", "answer"],
                  ["answer", "compute", "answer"], ["compute"] * 6 + ["answer"]):
        assert not agents.validate_plan(agents.Plan(goal="Help", steps=steps))[0]
    assert not agents.validate_plan(agents.Plan(goal=" ", steps=["answer"]))[0]
    assert set(valid.model_dump()) == {"goal", "steps"}
    assert set(tools.REGISTRY) == {"compute", "search_services"}
    assert agents.review("Question", "Draft", []) is None


@pytest.mark.parametrize(("remaining", "expected"), [(None, 30.0), (50.0, 30.0), (0.25, 0.25)])
def test_planner_transport_uses_remaining_deadline(monkeypatch, remaining, expected):
    plan = agents.Plan(goal="Reply", steps=["answer"])
    result = SimpleNamespace(output=plan, usage=SimpleNamespace(input_tokens=12, output_tokens=7))
    run_sync = Mock(return_value=result)
    monkeypatch.setattr(agents.retry, "remaining_seconds", lambda: remaining)
    monkeypatch.setattr(agents.planner, "run_sync", run_sync)
    assert agents.make_plan("Hello") is plan
    assert run_sync.call_args.kwargs["model_settings"]["timeout"] == expected
    assert (plan._input_tokens, plan._output_tokens) == (12, 7)
    assert agents.MODEL_SETTINGS["timeout"] == 30.0


def test_expired_planner_deadline_makes_no_request(monkeypatch):
    run_sync = Mock()
    monkeypatch.setattr(agents.retry, "remaining_seconds", lambda: 0.0)
    monkeypatch.setattr(agents.planner, "run_sync", run_sync)
    with pytest.raises(TimeoutError):
        agents.make_plan("Hello")
    run_sync.assert_not_called()


@pytest.mark.parametrize("blank", [None, "  "])
def test_empty_terminal_reply_has_a_visible_partial_and_usage(blank):
    reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=blank))],
                            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=1))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=reply))))
    run = agent.run_task(client, SimpleNamespace(id="empty", question="Hello"))
    assert run.empty_response and "The model returned no answer" in run.answer
    assert (run.input_tokens, run.output_tokens) == (10, 1)


def test_public_application_store_never_reads_resident_file(monkeypatch):
    def private_load(*args):
        raise AssertionError("The public entry point opened the private store")

    monkeypatch.setattr(memory.MemoryStore, "load", private_load)
    monkeypatch.setattr(search, "public_search", lambda question, k: [question] * k)
    assert memory.public_store().search("Another resident", "public evidence") == ["public evidence"] * 3


@contextmanager
def application_server(store, tokens):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    principals = {name: hashlib.sha256(token.encode()).hexdigest() for name, token in tokens.items()}
    env = dict(os.environ, PORT=str(port), WEEK06_IPV6="0", WEEK06_STORE=str(store),
               WEEK06_PRINCIPALS=json.dumps(principals), PYTHONDONTWRITEBYTECODE="1")
    log_path = store.parent / f"server-{port}.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-m", "app.mcp_server"], env=env,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 20
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.25):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError(f"MCP startup failed: {log_path.read_text(encoding='utf-8')}")
            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


def test_application_mcp_catalog_and_authorization_across_servers(tmp_path):
    async def catalog(url):
        async with Client(url, mode="2026-07-28") as client:
            return sorted(tool.name for tool in (await client.list_tools()).tools)

    resident, other = "Synthetic Alice", "Synthetic Bob"
    tokens = {name: secrets.token_urlsafe(32) for name in (resident, other)}
    store = tmp_path / "memory.json"
    with application_server(store, tokens) as first, application_server(store, tokens) as second:
        names = asyncio.run(catalog(first))
        assert names == ["case_subject", "forget", "open_case", "recall", "remember"]
        case = value(call(first, tokens[resident], "open_case", subject=resident))
        handle = value(call(first, tokens[resident], "remember", subject=resident,
                            kind="appointment", fact="Use the blue desk"))
        assert value(call(second, tokens[resident], "case_subject", handle=case)) == resident
        assert value(call(second, tokens[resident], "recall", subject=resident,
                          query="appointment")) == ["Use the blue desk"]
        for token in (None, tokens[other]):
            check_denied(call(second, token, "recall", subject=resident, query="appointment"),
                         "recall", "Access denied")
        assert value(call(second, tokens[other], "forget", handle=handle)) is False
        assert value(call(first, tokens[resident], "forget", handle=handle)) is True
        assert value(call(second, tokens[resident], "recall", subject=resident, query="appointment")) == []
        print("Catalog over HTTP:", ", ".join(names))
        print("Authorized cross-server recall returned 'Use the blue desk'. "
              "Anonymous and foreign recall were denied. Owner deletion was visible on both servers.")
    logs = "\n".join(path.read_text(encoding="utf-8") for path in tmp_path.glob("server-*.log"))
    assert logs
    if any(token in logs for token in tokens.values()) or "authorization: bearer" in logs.casefold():
        raise AssertionError("The server log disclosed a synthetic credential.")
    print("Both server logs excluded the synthetic bearer credentials.")
