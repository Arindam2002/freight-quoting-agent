# Project 1 progress log

Kept up to date as we go, so either of us can pick up without rereading the conversation.
Design: [project-1-design.md](project-1-design.md). Rules: never open
`external/.../tests/contract.json`; never read `.env`; don't tune prompts to the real case.

## Where we are

| Step | Status | Commit |
|---|---|---|
| 0–3 | Done: fake world, case generator, checker, agent loop, traces, Phoenix | `98bfdc2` |
| 4 | Done: notebook + per-email driver (fresh context per email) | `98bfdc2`, `51b3ffa` |
| 5 (part) | Done: `supplier_directory` tool (the `group_senders` idea) | `dbe2164` |
| 7 (part) | Done: seed 8 recall fix, before/after below | `dbe2164` |
| **8a** | Done: `McpWorld` (MCP client), real identity field names, `run_events(world)` | `abe74a5` |
| **8b** | Done: free shape check against their real server; FakeWorld now matches its shapes | this commit |
| 8c | Next: Harbor adapter + `run_real` script | |
| 8d | Then: real run(s) with their judge (you run it) | |
| 9 | Experiments: notebook vs growing conversation; Opus vs Sonnet | |
| 10 | README + write-up | |

## Results so far

**Synthetic cases (our checker, Opus 5.5, effort medium)**

| | seed 7 | seed 8 | seed 9 | seed 10 | seed 11 |
|---|---|---|---|---|---|
| Before directory | 100 | **73.3** | 100 | 100 | 100 |
| After directory | 100 | **100 ×3** | 100 | 100 | 100 |

- Seed 8 failure: the agent found Crescent and Blue Dhow but skipped them as "less recent"
  (the prompt said "a good supplier *recently* quoted"). The fix was the directory plus the
  "ask every active supplier on the lane, up to 5" rule.
- First email: tool calls ~13 → ~6, cost ~$0.18 → ~$0.125. Case cost ~$0.68 → ~$0.65.
- Before traces are saved in `traces/before-directory/` (not in git).

## Step 8 findings (from the real server, read-only, no model calls)

How to run the check again: start their containers (below), then
`uv run python -m quoting.scripts.check_server --terms KWI Kuwait`.

1. **Identity fields** are `organization` / `owned_mailbox_domains`, not `company` / `domain`.
   Fixed everywhere in 8a. Would have crashed the first email.
2. **`read_thread` shape** is `{"history": {"items": [oldest first]}, "released_events": [...]}`,
   not `{"items": [...]}`. The directory read nothing and found **0 suppliers**. Fixed:
   FakeWorld now returns the same shape; the directory reads it.
3. **Recipients** are `{"email", "name"}` objects, not strings. FakeWorld now matches.
4. **Busy terms**: "Kuwait" matches 577 past emails; the old 3-page cap read only the newest
   150 and found 2 suppliers. Now up to 20 pages per term, and any term that's still cut short
   is reported in `terms_with_more_mail_than_read`. Result: **4 suppliers**, 124 mailbox calls,
   1.4 s, ~3,200 tokens. "KWI" matches nothing in history.
5. Remaining differences are extra metadata on their side (`grant_id`, `message_id`,
   timestamps) that our code doesn't read. Harmless.
6. Their server also offers `read_mail_original`, `list_documents`, `get_document`. We don't
   use them yet (attachments are a known gap: 4 PDFs and 6 images in the case).

How Harbor connects an agent (checked in Harbor's code): it reads `[[environment.mcp_servers]]`
from `task.toml` and passes them to the agent class as `self.mcp_servers` (url, transport,
headers). The class must declare `capabilities.mcp_servers = True`. The agent runs inside the
`main` container (python:3.12 + mcp), because the server is only reachable on Docker's network.

To start their server locally for a check (port 8765), from
`external/nidaba-courier-pune-kuwait/environment`, with an override file that gives `main` a
`build: .` and maps `forwarder-world` port `127.0.0.1:8765:8000`:
`docker compose -p fb-smoke -f docker-compose.yaml -f <override> up -d --build history-db forwarder-world`
and `... down -v` afterwards.

## Open decisions (yours)

1. **Courier vs air in the prompt.** Our quote rules say "air: chargeable weight cm³/6000".
   The real job is courier (divisor usually 5000). Proposal: make the rule depend on the mode.
   General forwarding knowledge, not tuning to the answer.
2. **Attachments.** First real run without them; check the judge's reasons to see if it cost points.

## Known to-dos for 8c

- `loop.py` / `driver.py` import OpenInference/OpenTelemetry, which are dev-only dependencies.
  Make tracing optional so the agent imports cleanly in their container.
- Copy traces out of the container into Harbor's logs folder so we can open the viewer.
- The opening message lists all 130 sending addresses every email (~3k tokens, ~1 cent each).
