"""Authorization over streamable HTTP using MCP revision 2026-07-28."""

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
from pathlib import Path

import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

SERVER = Path(__file__).resolve().parents[1] / "starter" / "mcp_server.py"
ALICE, BOB = "Synthetic Alice", "Synthetic Bob"


@pytest.fixture
def tokens():
    return {resident: secrets.token_urlsafe(32) for resident in (ALICE, BOB)}


@contextmanager
def server(store, tokens):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    principals = {name: hashlib.sha256(token.encode()).hexdigest()
                  for name, token in tokens.items()}
    env = {**os.environ, "PORT": str(port), "WEEK06_IPV6": "0", "WEEK06_STORE": str(store),
           "WEEK06_PRINCIPALS": json.dumps(principals)}
    log_path = store.parent / f"server-{port}.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-u", str(SERVER)],
                                   cwd=store.parent, env=env,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 20
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                pytest.fail(f"Server did not start: {log_path.read_text(encoding='utf-8')}")
            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


def call(url, token, tool, **args):
    async def request():
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx2.AsyncClient(headers=headers, trust_env=False) as http:
            transport = streamable_http_client(url, http_client=http)
            async with Client(transport, mode="2026-07-28") as client:
                return await client.call_tool(tool, args)
    return asyncio.run(request())


def value(result):
    assert not result.is_error, result.content
    return result.structured_content["result"]


def check_denied(result, tool, expected):
    assert result.is_error
    assert result.structured_content is None
    assert len(result.content) == 1
    message = result.content[0].text.removeprefix(f"Error executing tool {tool}: ")
    assert message.rstrip(".") == expected


def test_case_owner_survives_other_instance_and_restart(tmp_path, tokens):
    store = tmp_path / "store.json"
    with server(store, tokens) as first, server(store, tokens) as second:
        case = value(call(first, tokens[ALICE], "open_case", subject=ALICE))
        fact = value(call(first, tokens[ALICE], "remember", subject=ALICE,
                          kind="desk", fact="Use the blue desk"))
        assert value(call(second, tokens[ALICE], "case_subject", handle=case)) == ALICE
        assert value(call(second, tokens[ALICE], "recall", subject=ALICE,
                          query="desk")) == ["Use the blue desk"]
        assert store.is_file()
    with server(store, tokens) as restarted:
        assert value(call(restarted, tokens[ALICE], "case_subject", handle=case)) == ALICE
        for handle in (case, "case-absent"):
            check_denied(call(restarted, tokens[BOB], "case_subject", handle=handle),
                         "case_subject", "Case unavailable")
        assert value(call(restarted, tokens[ALICE], "forget", handle=fact)) is True
        assert value(call(restarted, tokens[ALICE], "recall", subject=ALICE, query="desk")) == []


def test_direct_tools_enforce_subject_and_fact_ownership(tmp_path, tokens):
    store = tmp_path / "store.json"
    with server(store, tokens) as url:
        fact = value(call(url, tokens[ALICE], "remember", subject=ALICE,
                          kind="desk", fact="Use the blue desk"))
        original = store.read_bytes()
        for tool, args in (
            ("open_case", {"subject": ALICE}),
            ("recall", {"subject": ALICE, "query": "desk"}),
            ("remember", {"subject": ALICE, "kind": "desk", "fact": "Use the red desk"}),
        ):
            check_denied(call(url, tokens[BOB], tool, **args), tool, "Access denied")
        for handle in (fact, "fact-absent"):
            assert value(call(url, tokens[BOB], "forget", handle=handle)) is False
        assert value(call(url, tokens[BOB], "recall", subject=BOB, query="desk")) == []
        assert store.read_bytes() == original


def test_missing_or_invalid_bearer_denied_on_every_tool(tmp_path, tokens):
    store = tmp_path / "store.json"
    with server(store, tokens) as url:
        case = value(call(url, tokens[ALICE], "open_case", subject=ALICE))
        fact = value(call(url, tokens[ALICE], "remember", subject=ALICE,
                          kind="desk", fact="Use the blue desk"))
        original = store.read_bytes()
        for token in (None, secrets.token_urlsafe(32)):
            for tool, args in (
                ("open_case", {"subject": ALICE}),
                ("case_subject", {"handle": case}),
                ("recall", {"subject": ALICE, "query": "desk"}),
                ("remember", {"subject": ALICE, "kind": "desk", "fact": "Use the red desk"}),
                ("forget", {"handle": fact}),
            ):
                check_denied(call(url, token, tool, **args), tool, "Access denied")
        assert store.read_bytes() == original
