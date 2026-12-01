"""Block 2, first half: call the memory tools over MCP. TODO 6.

    python mcp_server.py &          # in one terminal
    PORT=8001 python mcp_server.py & # and a second instance
    python 01_mcp_client.py

Three things happen here and the third is the one to watch.
"""

from __future__ import annotations

import asyncio
import os

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

SUBJECT = "A. Muller"
REVISION = "2026-07-28"
LOOPBACK = "[::1]" if os.environ.get("WEEK06_IPV6") == "1" else "127.0.0.1"


def text_of(result) -> str:
    content = getattr(result, "content", result)
    if isinstance(content, list) and content:
        return getattr(content[0], "text", str(content[0]))
    return str(content)


async def call(port: int, tool: str, **args):
    # MCP 2026-07-28: carry the bearer on each HTTP request, outside the model's arguments.
    token = os.environ.get("WEEK06_TOKEN")
    if not token:
        raise RuntimeError("Set WEEK06_TOKEN to the resident's provisioned credential.")
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, trust_env=False) as http:
        transport = streamable_http_client(f"http://{LOOPBACK}:{port}/mcp", http_client=http)
        async with Client(transport, mode=REVISION) as client:
            result = await client.call_tool(tool, args)
            if result.is_error:
                raise RuntimeError(text_of(result))
            return result


async def main() -> int:
    """TODO 6. Three steps, and the third has a warning attached.

    1. Connect to :8000 and print the tool catalog. Seeing it arrive over
       HTTP is what makes the boundary real: these tools are not in this
       process.

    2. Call open_case and then remember on :8000. Watch
       artifacts/memory_store.json change while it runs.

    3. Redeem the SAME handle on :8001, the second instance, and recall from
       it.

    The warning: step 3 on its own does not prove the protocol is stateless.
    It would work under the old session-based protocol too, because each
    call opens its own connection and the state is on disk. It shows that a
    file is a file. 02_stateless.py is the demonstration that actually
    distinguishes the two, and it is the next thing you run.
    """
    # MCP 2026-07-28: discover the public catalog over HTTP.
    async with Client(f"http://{LOOPBACK}:8000/mcp", mode=REVISION) as client:
        catalog = await client.list_tools()
    print("Tools on 8000:", sorted(tool.name for tool in catalog.tools))

    case = text_of(await call(8000, "open_case", subject=SUBJECT))
    fact = "The synthetic resident prefers a morning appointment."
    handle = text_of(await call(8000, "remember", subject=SUBJECT, kind="appointment", fact=fact))
    print(f"8000 opened {case} and saved {handle}")

    subject = text_of(await call(8001, "case_subject", handle=case))
    recalled = await call(8001, "recall", subject=subject, query="appointment")
    facts = recalled.structured_content["result"]
    print(f"8001 resolved {case} to {subject!r} and recalled {facts!r}")
    return 0 if subject == SUBJECT and fact in facts else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
