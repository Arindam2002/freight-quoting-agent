"""The mailbox contract the agent talks to.

The agent never knows whether it is talking to FakeWorld (generated cases,
free, for development) or to Sidecar's real `forwarder_bench` MCP server
(the LogiBench task). Both implement this Protocol, so the agent code is the
same in both places.

Every method returns a plain dict, exactly like the MCP tools do. Errors are
returned as {"error": "..."} rather than raised, because that is what the real
server does: the model reads the error text and can correct itself.
"""

from typing import Protocol


class MailboxClient(Protocol):
    def who_am_i(self) -> dict:
        """Who the agent works for (company, sending accounts) and the current business clock."""
        ...

    def next_event(self) -> dict:
        """Release the next email in the replay. Returns {"done": True} at the end."""
        ...

    def complete_event(self, event_id: str, note: str) -> dict:
        """Close the current email, saying what was done or why nothing was needed."""
        ...

    def search_mail(self, query: str, limit: int = 20, offset: int = 0) -> dict:
        """Literal substring match on subject, snippet or sender. Not semantic."""
        ...

    def read_mail(self, email_id: str, offset: int = 0, limit: int = 4000) -> dict:
        """Read one email's body in pages of characters. Future mail is unavailable."""
        ...

    def read_thread(self, thread_id: str, limit: int = 20, offset: int = 0) -> dict:
        """List the visible emails in one thread (summaries, no bodies)."""
        ...

    def draft_email(self, draft_id: str, event_id: str, from_email: str, to: list[str],
                    cc: list[str], subject: str, body: str, evidence_ids: list[str]) -> dict:
        """Save a draft reply against the current email. Nothing is ever sent."""
        ...

    def list_drafts(self) -> dict:
        """Every draft saved so far in this run."""
        ...

    def list_documents(self, email_id: str, limit: int = 20, offset: int = 0) -> dict:
        """Attachment metadata (id, filename, content_type, size) of one visible email."""
        ...

    def download_document(self, document_id: str) -> dict:
        """{"filename", "data": the file's bytes} of a visible email's attachment."""
        ...
