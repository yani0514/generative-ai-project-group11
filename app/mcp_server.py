"""The memory store, exposed over MCP. TODO 4 and 5.

    python mcp_server.py            # serves on 8000
    PORT=8001 python mcp_server.py  # a second instance, same store

Targets MCP specification revision 2026-07-28. Every place this file relies
on that revision carries the date in a comment, because the protocol runs a
twelve month deprecation policy and a file without a date is a file nobody
can safely re-check.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
from pathlib import Path

from .memory import DEFAULT_PATH, MemoryStore

try:
    from mcp.server import MCPServer   # revision 2026-07-28. SDK v1 had FastMCP.
    from mcp.server.mcpserver import Context
except ImportError as exc:             # noqa: BLE001
    raise SystemExit(
        "Could not import MCPServer from mcp.server.\n"
        "The stable v1 line has no MCPServer class, so an unpinned install\n"
        "resolves to something that cannot run this file. Install the pin:\n"
        "    pip install --pre 'mcp==2.0.0rc1'\n"
    ) from exc


app = MCPServer("memory-desk")


# --------------------------------------------------------------------------
# TODO 4. The memory tools, over the wire.
# --------------------------------------------------------------------------
#
# These are the same three methods you wrote in block 1. What is new is that
# the description is now an interface contract for a model that is not in
# this process, which is the same lesson as week 4's tool schemas one layer
# further out.
#
# The store is loaded per call rather than held in a module global. That
# looks wasteful and it is the point: two server instances share one file, so
# each call reads the current state rather than a copy it cached at startup.
# A server that caches the store in memory is a server with session state
# hiding inside it, whatever the protocol says.

# TODO 4. Wrap the three memory methods as MCP tools.
#
#   remember(subject, kind, fact) -> handle
#   recall(subject, query, k=3)   -> list of facts
#   forget(handle)                -> bool
#
# Two things that are not obvious.
#
# The docstring becomes the tool description that a model in another process
# reads, so it is prompt engineering rather than documentation. Say what the
# tool returns, when NOT to use it, and what an empty result means, exactly
# as in week 4.
#
# Load the store per call rather than holding it in a module global. That
# looks wasteful and it is the point: two instances share one file, so each
# call must read the current state. A server that caches the store at startup
# has session state hiding inside it, whatever the protocol says.

def _store() -> MemoryStore:
    return MemoryStore.load(Path(os.environ.get("WEEK06_STORE", DEFAULT_PATH)))


def _principal(ctx: Context) -> str:
    # MCP 2026-07-28: the SDK injects this request's HTTP headers outside the tool schema.
    scheme, _, token = (ctx.headers or {}).get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        digest = hashlib.sha256(token.encode()).hexdigest()
        principals = json.loads(os.environ.get("WEEK06_PRINCIPALS", "{}"))
        owners = [name for name, expected in principals.items()
                  if secrets.compare_digest(expected, digest)]
        if len(owners) == 1:
            return owners[0]
    raise PermissionError("Access denied")


def _require_subject(ctx: Context, subject: str) -> None:
    if _principal(ctx) != subject:
        raise PermissionError("Access denied")


@app.tool()
def remember(subject: str, kind: str, fact: str, *, ctx: Context) -> str:
    """Save a resident-supplied fact and return its deletion handle.

    Use your authorized subject, the field name as kind, and its current text.
    Writing the same field replaces it. Do not store guesses or another
    resident's information. Access denied means the fact was not written.
    """
    _require_subject(ctx, subject)
    return _store().write(subject, kind, fact)


@app.tool()
def recall(subject: str, query: str, k: int = 3, *, ctx: Context) -> list[str]:
    """Find up to k remembered facts for your authorized subject by field or meaning.

    Use this for remembered details, never for another resident or general
    policy. Single words look up a field or term. Use a phrase for semantic
    recall. An empty list means no relevant match or a nonpositive limit.
    Ask the resident for missing information. Access denied means no read.
    """
    _require_subject(ctx, subject)
    return _store().search(subject, query, k)


@app.tool()
def forget(handle: str, *, ctx: Context) -> bool:
    """Delete one of your saved facts using its fact handle. Return true on deletion.

    Use only on an explicit deletion request. Do not supply a case handle.
    False means no fact available to this caller was deleted.
    """
    subject = _principal(ctx)
    store = _store()
    if any(f.handle == handle and f.subject == subject for f in store.facts):
        return store.forget(handle)
    return False


# --------------------------------------------------------------------------
# TODO 5. The handle, which is the week's central move.
# --------------------------------------------------------------------------
#
# open_case mints a name for a piece of ongoing state, and every later call
# takes that name as an ordinary argument.
#
# That is the lecture's claim made executable. MCP 2026-07-28 carries no
# session, so the state cannot hide in the transport. It has to be somewhere
# the request can point at, and the request is written by the model, so the
# state becomes something the model can see and reason about.
#
# Compare the two shapes:
#
#   session-based   the server remembers who you are between calls
#   stateless       you say who you are, every time, in the call
#
# The second is more typing and it is the one that scales, because any
# request can land on any instance. 02_stateless.py measures that at the
# wire.

# TODO 5. open_case(subject) -> handle, and case_subject(handle) -> subject.
#
# The handle is the state. Later calls pass it as an ordinary argument
# instead of the server remembering who you are.
#
# Write the two tools, then answer this in DECISIONS.md: what would the
# server have had to hold between calls if there were no handle, and what
# would that cost you when a second instance appears behind a load balancer?

@app.tool()
def open_case(subject: str, *, ctx: Context) -> str:
    """Open a persistent case for your authorized subject and return its case handle.

    Pass that handle to case_subject on a later call. Do not open a case for
    a different resident. Access denied means no case was created.
    """
    _require_subject(ctx, subject)
    return _store().open_case(subject)


@app.tool()
def case_subject(handle: str, *, ctx: Context) -> str:
    """Resolve your case handle to its resident before recalling that resident's facts.

    Use a case handle from open_case, never a fact handle. An unavailable
    case gives the same error for unknown handles and other residents' cases.
    """
    principal = _principal(ctx)
    if _store().subject_of(handle) != principal:
        raise PermissionError("Case unavailable")
    return principal


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    host = "::1" if os.environ.get("WEEK06_IPV6") == "1" else "127.0.0.1"
    print(f"MCP revision 2026-07-28, streamable HTTP, stateless")
    print(f"http://{'[::1]' if host == '::1' else host}:{port}/mcp")
    # MCP 2026-07-28 uses self-describing requests. Set stateless_http=True
    # so the SDK's compatibility HTTP path also runs without session state.
    asyncio.run(app.run_streamable_http_async(
        host=host, port=port, stateless_http=True))
