"""Supplier directory: who has answered our requests on a lane, gathered by code in one call.

Without it, the agent ran ~9 searches on the first email, read the raw results, and chose
suppliers from a scattered view. Here code does the sweep and the counting, and the agent
gets one compact table to judge from.

It uses only the mailbox tools the agent already has (search_mail, read_thread), so it works
the same on our FakeWorld and on Sidecar's real server, where there is no "list all mail".

    agent: supplier_directory(terms=["DOH", "Doha", "Qatar"])
      code: search each term ──> mails that mention the lane
            read_thread ──> who started each thread?
            we started it, they replied ──> they answered our request ──> supplier row
            they started it (customers, newsletters, ocean carriers) ──> "other senders"
            search each supplier's address ──> their latest few distinct emails
      agent: reads ~10 rows, decides who to ask

Code never decides who is inactive or who is "good": that is judgement, left to the model.
"""

from __future__ import annotations

from collections import Counter

from quoting.world.client import MailboxClient

PAGES_PER_TERM = 20       # 50 results a page: up to 1,000 emails per term
MAX_SUPPLIERS = 15        # rows shown; the rest are counted
MAX_TERMS = 8
LANE_MAILS_SHOWN = 3      # newest lane replies per supplier
LATEST_SHOWN = 4          # newest distinct emails per supplier

SUPPLIER_DIRECTORY = {
    "name": "supplier_directory",
    "description": (
        "Find who has answered our rate requests on a lane, in one call. Give a few short literal "
        "terms for the destination (airport code, city, country), e.g. ['DOH', 'Doha', 'Qatar']. "
        "Returns suppliers: outside senders who replied in a thread our staff started and that "
        "mentions a term, newest first, each with their lane replies and their latest few "
        "distinct emails (check these for notices such as closing a desk). Also returns other "
        "senders that mention the terms but did not answer our requests (customers, newsletters, "
        "carriers). Use it before choosing who to ask for a rate; use search_mail for anything else."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "terms": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                      "maxItems": MAX_TERMS,
                      "description": "short literal terms, 3+ characters each"},
        },
        "required": ["terms"],
    },
}


def _short(m: dict, terms: set[str] | None = None) -> dict:
    row = {"id": m["id"], "date": m["date"][:10], "subject": m["subject"],
           "first_line": m.get("snippet", "")}
    if terms is not None:
        row["matched"] = sorted(terms)
    return row


def _search(world: MailboxClient, query: str, limit: int, pages: int,
            truncated: list[str] | None = None) -> list[dict]:
    """Every hit for one term, history and released events, deduplicated by id.
    If there are more pages than allowed, the term is added to `truncated`."""
    found: dict[str, dict] = {}
    offset = 0
    for _ in range(pages):
        r = world.search_mail(query, limit=limit, offset=offset)
        if "error" in r:
            raise ValueError(f"search {query!r}: {r['error']}")
        for m in r["history"]["items"] + r.get("released_events", []):
            found[m["id"]] = m
        offset = r["history"]["next_offset"]
        if offset is None:
            break
    else:
        if truncated is not None:
            truncated.append(query)
    return list(found.values())


def build_directory(world: MailboxClient, terms: list[str], our_domains: set[str]) -> dict:
    terms = list(dict.fromkeys(t.strip() for t in terms if len(t.strip()) >= 3))[:MAX_TERMS]
    if not terms:
        raise ValueError("Give at least one term of 3 or more characters")

    def ours(email: str) -> bool:
        return email.rsplit("@", 1)[-1].lower() in our_domains

    # 1. every mail that mentions the lane, and which terms it matched
    mails: dict[str, dict] = {}
    matched: dict[str, set[str]] = {}
    truncated: list[str] = []
    for term in terms:
        for m in _search(world, term, limit=50, pages=PAGES_PER_TERM, truncated=truncated):
            mails[m["id"]] = m
            matched.setdefault(m["id"], set()).add(term)

    # 2. who started each thread (one read_thread per thread, cached)
    starter: dict[str, str] = {}

    def started_by(thread_id: str) -> str:
        if thread_id not in starter:
            r = world.read_thread(thread_id, limit=1)
            # Oldest first: past mail comes before anything released during the replay.
            items = (r.get("history") or {}).get("items") or r.get("released_events") or []
            starter[thread_id] = items[0]["from_email"].lower() if items else ""
        return starter[thread_id]

    # 3. split senders: answered our request vs everyone else
    suppliers: dict[str, dict] = {}
    others: Counter = Counter()
    for m in sorted(mails.values(), key=lambda m: m["date"], reverse=True):
        sender = m["from_email"].lower()
        if ours(sender):
            continue
        if ours(started_by(m["thread_id"])):
            row = suppliers.setdefault(sender, {"email": sender, "name": m.get("from_name", ""),
                                                "lane_replies": 0, "newest_lane_replies": []})
            row["lane_replies"] += 1
            if len(row["newest_lane_replies"]) < LANE_MAILS_SHOWN:
                row["newest_lane_replies"].append(_short(m, matched[m["id"]]))
        else:
            others[sender] += 1
    for sender in suppliers:
        others.pop(sender, None)

    # 4. rank, keep the top rows, and fetch each shown supplier's latest distinct emails,
    #    so notices like "closing our desk" show up
    ranked = sorted(suppliers.values(),
                    key=lambda r: r["newest_lane_replies"][0]["date"], reverse=True)
    shown = ranked[:MAX_SUPPLIERS]
    for row in shown:
        seen, latest = set(), []
        for m in sorted(_search(world, row["email"], limit=20, pages=1),
                        key=lambda m: m["date"], reverse=True):
            if m["from_email"].lower() != row["email"] or m.get("snippet") in seen:
                continue                      # skip repeats such as identical invoices
            seen.add(m.get("snippet"))
            latest.append(_short(m))
            if len(latest) == LATEST_SHOWN:
                break
        row["latest_distinct_mail"] = latest

    return {
        "terms": terms,
        "suppliers": shown,
        "more_suppliers_not_shown": len(ranked) - len(shown),
        "terms_with_more_mail_than_read": truncated,
        "other_senders": [{"email": e, "mails": n} for e, n in others.most_common(MAX_SUPPLIERS)],
        "how_built": ("suppliers = outside senders who replied in a thread our staff started "
                      "that mentions a term. Whether they still serve the lane is your call: "
                      "read latest_distinct_mail."),
    }


def handle_directory(world: MailboxClient, args: dict) -> tuple[dict, bool]:
    """Tool entry point. Returns (result, is_error)."""
    actor = world.who_am_i()["actor"]
    domains = {d.lower() for d in actor["owned_mailbox_domains"]} | {a.rsplit("@", 1)[-1].lower()
                                           for a in actor["available_senders"]}
    try:
        return build_directory(world, args.get("terms") or [], domains), False
    except ValueError as exc:
        return {"error": str(exc)}, True
