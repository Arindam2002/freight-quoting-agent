"""Attachments: listed in code in the opening message; read_attachment hands one to Claude.

Claude reads PDFs and images itself, so a tool result can carry the file as a document or
image block: no PDF parser, no OCR. The file type comes from the file's first bytes, not
its name.
"""

from __future__ import annotations

import base64
import json

from quoting.world.client import MailboxClient

MB = 1024 * 1024
# (first bytes, block type, media type, API size limit)
KINDS = [
    (b"%PDF", "document", "application/pdf", 32 * MB),
    (b"\x89PNG", "image", "image/png", 5 * MB),
    (b"\xff\xd8\xff", "image", "image/jpeg", 5 * MB),
    (b"GIF8", "image", "image/gif", 5 * MB),
]

READ_ATTACHMENT = {
    "name": "read_attachment",
    "description": (
        "Open one attachment of a visible email and see its contents: PDFs and images (png, "
        "jpeg, gif). Use a document id from the ATTACHMENTS list. Invoices, packing lists and "
        "rate sheets often hold details the email body leaves out."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"document_id": {"type": "string"}},
        "required": ["document_id"],
    },
}


def attachment_lines(world: MailboxClient, email_id: str) -> str:
    """One line per attachment of this email, or "" if it has none (or they can't be listed)."""
    items = world.list_documents(email_id, limit=50).get("items", [])
    return "\n".join(
        f"- {d['id']}: {d.get('filename') or 'unnamed'} ({d.get('content_type') or 'unknown type'}"
        + (f", {d['size'] // 1024 + 1} KB)" if d.get("size") else ")")
        for d in items)


def handle_read_attachment(world: MailboxClient, args: dict) -> tuple[str | list[dict], bool]:
    got = world.download_document(args.get("document_id", ""))
    if "error" in got:
        return json.dumps(got), True
    data = got["data"]
    for magic, block, media_type, limit in KINDS:
        if data.startswith(magic):
            if len(data) > limit:
                return json.dumps({"error": f"File too large to read ({len(data) // MB} MB)"}), True
            return [{"type": "text", "text": f"Attachment {got.get('filename') or ''}"},
                    {"type": block, "source": {"type": "base64", "media_type": media_type,
                                               "data": base64.b64encode(data).decode()}}], False
    return json.dumps({"error": "Unsupported file type: only PDFs and images can be read"}), True
