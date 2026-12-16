"""Free pre-flight check against a forwarder_bench MCP server: shapes, timing, the directory.

Read-only: who_am_i, search_mail, read_mail, read_thread and supplier_directory over past mail.
Never calls next_event, drafts nothing, makes no model calls. Prints structure and sizes,
not mail content, so we check that our code fits their server without tuning to the case.

    uv run python -m quoting.scripts.check_server --url http://127.0.0.1:8765/mcp \
        --task external/nidaba-courier-pune-kuwait/task.toml --terms KWI Kuwait
"""

from __future__ import annotations

import argparse
import json
import time
import tomllib

from quoting.agent.directory import handle_directory
from quoting.cases.generate import air_revision
from quoting.world.fake import FakeWorld
from quoting.world.mcp_world import McpWorld


def shape(value, depth: int = 0):
    """The structure of a JSON value: dict keys and value types, first list item only."""
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in sorted(value.items())} if depth < 4 else "dict"
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def diff(ours, theirs, path="") -> list[str]:
    """Places where our fake world's shape differs from theirs (keys missing or extra, types)."""
    if isinstance(ours, dict) and isinstance(theirs, dict):
        out = [f"{path}.{k}: only in theirs" for k in theirs.keys() - ours.keys()]
        out += [f"{path}.{k}: only in ours" for k in ours.keys() - theirs.keys()]
        for k in ours.keys() & theirs.keys():
            out += diff(ours[k], theirs[k], f"{path}.{k}")
        return out
    if isinstance(ours, list) and isinstance(theirs, list):
        return diff(ours[0], theirs[0], path + "[]") if ours and theirs else []
    if ours != theirs and "NoneType" not in (ours, theirs):
        return [f"{path}: ours {ours}, theirs {theirs}"]
    return []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8765/mcp")
    ap.add_argument("--task", default="external/nidaba-courier-pune-kuwait/task.toml")
    ap.add_argument("--terms", nargs="+", required=True)
    args = ap.parse_args()
    server = tomllib.loads(open(args.task).read())["environment"]["mcp_servers"][0]

    fake = FakeWorld(air_revision(7))
    with McpWorld(args.url, headers=server["headers"]) as real:
        print("tools offered:", real.tool_names())

        me = real.who_am_i()
        actor = me["actor"]
        print("\nwho_am_i: actor fields", sorted(actor), "| senders:", len(actor["available_senders"]),
              "| domains:", actor["owned_mailbox_domains"])

        hits = real.search_mail(args.terms[-1], limit=5)
        first = hits["history"]["items"][0]
        samples = {
            "who_am_i": (fake.who_am_i(), me),
            "search_mail": (fake.search_mail("Kuwait", limit=5), hits),
            "read_mail": (fake.read_mail(fake.history[0]["id"]), real.read_mail(first["id"])),
            "read_thread": (fake.read_thread(fake.history[0]["thread_id"]),
                            real.read_thread(first["thread_id"])),
        }
        print("\nshape differences (our FakeWorld vs their server):")
        for tool, (ours, theirs) in samples.items():
            found = diff(shape(ours), shape(theirs))
            print(f"  {tool}: {'same' if not found else ''}")
            for line in found:
                print(f"     {line}")
        print("\nfirst search hit, structure only:", json.dumps(shape(first)))

        calls_before = len(real.audit)
        t = time.time()
        result, is_error = handle_directory(real, {"terms": args.terms})
        seconds = time.time() - t
        if is_error:
            print("\nsupplier_directory ERROR:", result)
            return
        size = len(json.dumps(result, ensure_ascii=False))
        print(f"\nsupplier_directory({args.terms}): {seconds:.1f}s, "
              f"{len(real.audit) - calls_before} mailbox calls, {size} chars (~{size // 4} tokens)")
        print(f"  suppliers: {len(result['suppliers'])}, other senders: {len(result['other_senders'])}")
        for term in args.terms:
            n = sum(1 for c in real.audit[calls_before:]
                    if c["tool"] == "search_mail" and c["kwargs"]["query"] == term)
            cut = term in result["terms_with_more_mail_than_read"]
            print(f"  term {term!r}: {n} search page(s){'  <- more mail than the cap, NOT all read' if cut else ''}")
        print(f"  supplier rows not shown: {result['more_suppliers_not_shown']}")
        print("\nlist_drafts (read-only):", json.dumps(shape(real.list_drafts())))


if __name__ == "__main__":
    main()
