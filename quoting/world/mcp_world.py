"""McpWorld: the same MailboxClient, talking MCP to Sidecar's real `forwarder_bench` server.

The agent code doesn't change: run_events(world, ...) gets an McpWorld instead of a FakeWorld.

    sync agent code ──────> McpWorld.search_mail(...)          plain method call, blocks
                              └─ portal.call(...)               hop onto a background event loop
                                   └─ ClientSession.call_tool   MCP over streamable HTTP
                                        └─ LogiBench server ──> {"history": ...} or {"error": ...}

Why the background loop: the official mcp client is async-only, while the loop and driver
are ordinary synchronous code. An anyio "blocking portal" runs one event loop in a thread
and lets sync code call into it. The MCP session is opened once and reused for every call.

Errors stay as data, like FakeWorld: {"error": "..."} is returned, never raised, so the
model can read it and recover. Only a broken connection raises.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import ExitStack, asynccontextmanager

import httpx
from anyio.from_thread import start_blocking_portal
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def _open_session(url: str, headers: dict[str, str], timeout: float):
    # The LogiBench server can hold a response open while it works, hence the long read timeout.
    async with httpx.AsyncClient(headers=headers, follow_redirects=True,
                                 timeout=httpx.Timeout(timeout, read=300)) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


def _root(exc: BaseException) -> str:
    """anyio wraps failures in ExceptionGroups; dig out the first real cause (e.g. a 401)."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}"


def _decode(result) -> dict:
    """An MCP tool result -> the plain dict FakeWorld would have returned."""
    text = "".join(c.text for c in result.content if getattr(c, "type", None) == "text")
    if result.isError:                              # e.g. bad arguments, server-side crash
        return {"error": text or "tool failed"}
    try:
        data = json.loads(text)
    except ValueError:
        data = result.structuredContent
        if data is None:
            return {"error": f"unreadable tool reply: {text[:200]}"}
    return data if isinstance(data, dict) else {"result": data}


class McpWorld:
    def __init__(self, url: str, headers: dict[str, str] | None = None, timeout: float = 30.0):
        self.audit: list[dict] = []          # same shape as FakeWorld.audit
        self._stack = ExitStack()
        try:
            self._portal = self._stack.enter_context(start_blocking_portal())
            self._session = self._stack.enter_context(
                self._portal.wrap_async_context_manager(_open_session(url, headers or {}, timeout)))
        except Exception as exc:
            self._stack.close()
            raise ConnectionError(f"could not open an MCP session at {url}: {_root(exc)}") from exc

    def close(self) -> None:
        self._stack.close()

    def __enter__(self) -> "McpWorld":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def tool_names(self) -> list[str]:
        return sorted(t.name for t in self._portal.call(self._session.list_tools).tools)

    def _call(self, tool: str, **arguments) -> dict:
        result = _decode(self._portal.call(self._session.call_tool, tool, arguments))
        self.audit.append({"tool": tool, "args": (), "kwargs": arguments, "result": result})
        return result

    # ---- the MailboxClient methods: same names and arguments as the LogiBench server ----

    def who_am_i(self) -> dict:
        return self._call("who_am_i")

    def next_event(self) -> dict:
        return self._call("next_event")

    def complete_event(self, event_id: str, note: str) -> dict:
        return self._call("complete_event", event_id=event_id, note=note)

    def search_mail(self, query: str, limit: int = 20, offset: int = 0) -> dict:
        return self._call("search_mail", query=query, limit=limit, offset=offset)

    def read_mail(self, email_id: str, offset: int = 0, limit: int = 4000) -> dict:
        return self._call("read_mail", email_id=email_id, offset=offset, limit=limit)

    def read_thread(self, thread_id: str, limit: int = 20, offset: int = 0) -> dict:
        return self._call("read_thread", thread_id=thread_id, limit=limit, offset=offset)

    def draft_email(self, draft_id: str, event_id: str, from_email: str, to: list[str],
                    cc: list[str], subject: str, body: str, evidence_ids: list[str]) -> dict:
        return self._call("draft_email", draft_id=draft_id, event_id=event_id,
                          from_email=from_email, to=to, cc=cc, subject=subject, body=body,
                          evidence_ids=evidence_ids)

    def list_drafts(self) -> dict:
        return self._call("list_drafts")

    def list_documents(self, email_id: str, limit: int = 20, offset: int = 0) -> dict:
        return self._call("list_documents", email_id=email_id, limit=limit, offset=offset)

    def download_document(self, document_id: str) -> dict:
        """get_document gives a private download link and a hash, not the file: fetch and check it."""
        doc = self._call("get_document", document_id=document_id)
        if "error" in doc:
            return doc
        try:
            response = httpx.get(doc["url"], timeout=60)
            response.raise_for_status()
        except (KeyError, httpx.HTTPError) as exc:
            return {"error": f"Download failed: {type(exc).__name__}"}
        if hashlib.sha256(response.content).hexdigest() != doc.get("sha256"):
            return {"error": "Downloaded bytes do not match the document's hash"}
        return {"filename": doc.get("filename"), "data": response.content}
