"""A local MCP server in front of FakeWorld, for tests: no Docker, no network beyond localhost.

It copies the outside of Sidecar's forwarder_bench server: the same tool names and
arguments, streamable HTTP at /mcp, and a bearer token. Behind it is FakeWorld, so a
test can run the very same calls directly and through MCP and expect the same answers.

    McpWorld ──HTTP──> uvicorn (thread) ──> FastMCP tools ──> holder.world (a FakeWorld)
"""

from __future__ import annotations

import hashlib
import socket
import threading
import time
from contextlib import contextmanager
from typing import List

import uvicorn
from mcp.server.fastmcp import FastMCP

from quoting.world.fake import FakeWorld

TOKEN = "test-token"


class Holder:
    """Lets one running server serve a fresh FakeWorld per test."""
    world: FakeWorld | None = None
    base: str = ""          # http://127.0.0.1:<port>, for document download links


def make_server(holder: Holder) -> FastMCP:
    mcp = FastMCP("forwarder_bench")
    w = lambda: holder.world  # noqa: E731

    @mcp.tool()
    def who_am_i() -> dict:
        return w().who_am_i()

    @mcp.tool()
    def next_event() -> dict:
        return w().next_event()

    @mcp.tool()
    def complete_event(event_id: str, note: str) -> dict:
        return w().complete_event(event_id, note)

    @mcp.tool()
    def search_mail(query: str, limit: int = 20, offset: int = 0) -> dict:
        return w().search_mail(query, limit, offset)

    @mcp.tool()
    def read_mail(email_id: str, offset: int = 0, limit: int = 4000) -> dict:
        return w().read_mail(email_id, offset, limit)

    @mcp.tool()
    def read_thread(thread_id: str, limit: int = 20, offset: int = 0) -> dict:
        return w().read_thread(thread_id, limit, offset)

    @mcp.tool()
    def draft_email(draft_id: str, event_id: str, from_email: str, to: List[str], cc: List[str],
                    subject: str, body: str, evidence_ids: List[str]) -> dict:
        return w().draft_email(draft_id, event_id, from_email, to, cc, subject, body, evidence_ids)

    @mcp.tool()
    def list_drafts() -> dict:
        return w().list_drafts()

    @mcp.tool()
    def list_documents(email_id: str, limit: int = 20, offset: int = 0) -> dict:
        return w().list_documents(email_id, limit, offset)

    @mcp.tool()
    def get_document(document_id: str) -> dict:
        """Like LogiBench: a download link and a hash, not the bytes."""
        got = w().download_document(document_id)
        if "error" in got:
            return got
        return {"id": document_id, "filename": got["filename"],
                "sha256": hashlib.sha256(got["data"]).hexdigest(),
                "url": f"{holder.base}/documents/{document_id}"}

    return mcp


async def _respond(send, status: int, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/octet-stream")]})
    await send({"type": "http.response.body", "body": body})


def require_token(app, holder: Holder):
    """ASGI wrapper: refuse requests without the bearer token, like the LogiBench server.
    Document links need no token (LogiBench signs them instead) and serve the FakeWorld's bytes."""
    async def guarded(scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/documents/"):
            got = holder.world.download_document(scope["path"].removeprefix("/documents/"))
            if "error" in got:
                return await _respond(send, 404, b"")
            return await _respond(send, 200, got["data"])
        if scope["type"] == "http":
            auth = dict(scope["headers"]).get(b"authorization", b"").decode()
            if auth != f"Bearer {TOKEN}":
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)
    return guarded


@contextmanager
def serve(holder: Holder):
    """Run the server on a free localhost port in a background thread; yield its URL."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    holder.base = f"http://127.0.0.1:{port}"
    app = make_server(holder).streamable_http_app()
    server = uvicorn.Server(uvicorn.Config(require_token(app, holder), host="127.0.0.1", port=port,
                                           log_level="warning", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("test MCP server did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
