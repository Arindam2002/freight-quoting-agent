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
| **8b** | Done: free shape check against their real server; FakeWorld now matches its shapes | `7237c08` |
| **8c** | Done: Harbor adapter, `run_real`, mode-aware quote rule, cleanup pass; free Harbor dry run passes | `9aba1c4` |
| 8d | Run 1: 60/100. Attachments added (`e97d35b`). **Run 2: 95/100**, see below | |
| 9 | Grid run (24 runs, $8.53): see "Step 9 results". Score-vs-cost chart done (not committed) | `dce7136` |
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

## Step 8c: running inside Harbor

Files: `quoting/harbor/agent.py` (the adapter Harbor loads), `quoting/harbor/prepare_task.py`
(one-off task fix), `quoting/scripts/run_real.py` (what runs inside the container).

What Harbor 0.28 needed, found by running it:

1. **Literal token in their task.toml.** Harbor 0.28 requires headers as `${VAR}`; with a
   literal token it silently reads the folder as an empty dataset ("Either datasets or tasks
   must be provided"). `prepare_task` copies the task to `external/...-harbor` and rewrites only
   that header to `Bearer ${FORWARDER_MCP_TOKEN}`, with the value in `harbor.env`. Disclose in
   the write-up.
2. **Capabilities**: the adapter must declare `mcp_servers=True` and `mcp_http_headers=True`.
3. **Package versions**: their container got the newest `mcp`, whose client API differs. The
   adapter now installs the exact versions from `uv.lock` (`uv export`).
4. **Logs**: `/logs/agent` is copied to the host only after the agent phase, so the adapter
   reads `run.log` / `usage.json` inside the container.
5. The judge needs `ANTHROPIC_API_KEY` even when verification is off (preflight check).
6. **Judge input path.** Their `tests/test.sh` reads `/artifacts/world.sqlite`; Harbor 0.28
   restores artifacts at their source path, `/run-dir/world.sqlite`. First real run (agent
   finished, $1.16, 29 model calls) got no score for this reason. `prepare_task` now rewrites
   that one path too.
7. **Judge reply parsing.** Their `tests/judge.py` reads `content[0]["text"]`, but the judge
   model (Opus 5.5) always thinks, so block 0 is thinking: `KeyError: 'text'` after a paid
   judge call. `prepare_task` now reads the first text block. Same model, prompt and scoring.
8. **Judge reasons kept.** `test.sh` left the judge's review in /tmp, so a run gave scores but no
   reasons. The copy also saves `REVIEW.json` and `SCORE.json` to `/logs/verifier` (ends up in
   the trial's `verifier/` folder). Scoring unchanged. Caution: the review is written against
   the answer key, so read it for *why* points were lost, never to tune prompts to this case.
   Disclose all four rewrites in the write-up.

Re-score a finished run without rerunning the agent:
`harbor trials regrade runs/harbor/<job>/<trial> -p external/nidaba-courier-pune-kuwait-harbor -o runs/regrade -y`

Also in 8c: the quote rule is now mode-aware (cm³/6000 air, cm³/5000 courier/express, unless
the supplier states its own divisor), and a cleanup pass (with an independent review) removed
dead code (step-3 script and prompt, committed generated JSON, unused fields and parameters),
moved shared test fixtures into `tests/conftest.py`, defined the default model/effort once in
`loop.py`, and made the checker read place names from the case instead of the generator.

**Free wiring check** (no model calls, no judge) — passes: connects as Nidaba, 11 tools,
directory finds 4 suppliers on "Kuwait" in 1.3 s:

```
PYTHONPATH=. ANTHROPIC_API_KEY=placeholder harbor run -p external/nidaba-courier-pune-kuwait-harbor \
  --env-file external/nidaba-courier-pune-kuwait-harbor/harbor.env \
  -a quoting.harbor.agent:FreightAgent -m claude-opus-5-5 \
  --ak dry_run=true --ak terms=Kuwait --disable-verification -o runs/harbor -y
```

**8d real run** (agent ~$1, judge a few $): same without the dry-run flags and
`--disable-verification`, with your real `ANTHROPIC_API_KEY` exported. Outputs land in
`runs/harbor/<job>/<trial>/agent/` (`summary.md`, `case.html`) and `verifier/` (the judge).

## Real run 1 (16 Dec): 60/100

Agent $1.16 (29 model calls), judge scored via `harbor trials regrade`.

| Part | Score |
|---|---|
| supplier_selection | **0 / 40** |
| cs_pricing_responsibility | 10 / 10 |
| deliverable_produced | 15 / 15 |
| commercial_correctness | 25 / 25 |
| follow_through | 10 / 10 |

Why supplier selection got 0: the customer's first email doesn't name the destination; it is
in the attached invoice / packing list, which our agent cannot read. So it drafted a
clarifying reply and no rate requests. Every later email was a colleague's own request, so it
(correctly) didn't repeat them. The quote itself (the supplier's revised door-to-door offer) was
judged fully correct. This is the known attachments gap, now measured.

## Attachments (added after run 1)

- **Opening message:** code calls `list_documents` for the email being worked and lists each
  attachment (id, filename, type, size). Same idea as the supplier directory: a fixed lookup
  done in code so the model can't forget it.
- **`read_attachment(document_id)`** (`quoting/agent/attachments.py`): `get_document` returns a
  private download link + sha256, not the file. `McpWorld.download_document` fetches it and
  checks the hash; the tool returns it to Claude as a PDF `document` block or an `image` block
  (type from the file's first bytes). Claude reads both natively: no parser, no OCR.
- **Traces** store `<N bytes>` in place of the base64 (`loop.loggable`).
- **Prompt:** one general line, "read attachments that may matter (invoices, packing lists, rate
  sheets, offers)". Not tuned to the case.
- **Synthetic test:** `air_revision(seed, in_attachment=True)` puts destination, pieces, weight
  and dims only in a packing-list PDF (`quoting/cases/pdf.py` writes it, no library).
  `run_case --attachment` runs it (paid). 13 new tests, 185 pass.
- **Free Harbor dry run** now also releases the first email and downloads its attachments:
  2 PDFs (~800 KB each), hashes match. Only types and sizes are printed, never contents.
- **Real run 2:** same command as run 1. The judge's reasons now land in `verifier/REVIEW.json`.

## Real run 2 (16 Dec): 95/100

Agent $1.50 (32 model calls). Same task, same judge; only change: attachments.

| Part | Run 1 | Run 2 |
|---|---|---|
| supplier_selection | 0 / 40 | **40 / 40** (recall 1.0) |
| cs_pricing_responsibility | 10 | 10 |
| deliverable_produced | 15 | 15 |
| commercial_correctness | 25 | 25 |
| follow_through | 10 | **5 / 10** |

At the first email the agent read both PDFs (~800 KB each), found the destination, and drafted
rate requests to two suppliers. Its first email cost $0.48 (run 1: less, no PDFs).

Lost 5 (judge, `verifier/REVIEW.json`): after the offers it drafted no follow-up questions
for things the quote depended on but the mail left unclear (an offer term, a delivery
contact), and no chaser to the customer. It only listed them as caveats in the quote. The
prompt says "if something is missing, quote anyway and say what is missing": it did exactly
that. A general fix would be "and draft the question to whoever can answer it", but that is
one run's evidence; decide before changing (risk of tuning to this case).
**Decided (16 Dec): changed.** The prompt now says "...quote anyway, say what is missing, and
draft the question to whoever can answer it (the supplier or the customer)". Disclose in the
write-up that the judge's feedback prompted it. Not yet re-run on the real case.

## Real run 3 (17 Dec): 95/100

Opus, notebook, with the chargeable_weight tool and the "draft the question" prompt line.
Agent $1.96 (34 model calls). Job `runs/harbor/2026-12-17__00-00-02`.
Parts are the same as run 2: 40 / 10 / 15 / 25 / 5. It called chargeable_weight once (3 kg), and
commercial correctness stayed at 25/25.

Follow-through is still 5/10, but for a narrower reason. The new prompt line partly worked: it now
drafts the open questions to the supplier, where run 2 had none. The judge still docks it for
two things. It never asks the customer for a usable delivery address and contact, and it never
drafts its own follow-up to the customer. **Decided: no more prompt changes on this.** A third
tweak would be tuning to this one case. Say so in the write-up.

## Step 9: experiments (built, not yet run)

- **Context modes** (`run_case --context notebook|conversation`): `conversation` keeps one message
  list for the whole case (`run_agent(history=...)` appends to it), no notebook and no
  `update_notebook` tool; "who we are" is said once. Only the prompt's memory paragraph differs
  (`prompts.NOTEBOOK_MEMORY` vs `CONVERSATION_MEMORY`). Tool calls left by an email that stopped
  early get "Not run" results, appended (never edit history).
- **Grid** (`quoting/scripts/experiment.py`): models × contexts × cases (seeds 7–11 + attachment
  seed 7) = 24 runs, 4 at a time, ~$12–20. Rows in `<out>/results.jsonl` (score, cost, model
  calls, peak context = largest single request, seconds), traces in `<out>/traces/`, tables in
  `<out>/results.md`. Same `--out` resumes; `--plan` and `--report` are free.

```
uv run python -m quoting.scripts.experiment --plan          # free: list the runs
uv run python -m quoting.scripts.experiment                 # paid: the whole grid
uv run python -m quoting.scripts.experiment --report        # free: reprint the tables
```

## Step 9 results (16 Dec, synthetic cases, our checker, effort medium, 1 run per cell)

| model | context | mean score | min | gate | mean cost | model calls | peak context | seconds |
|---|---|---|---|---|---|---|---|---|
| Opus 5.5 | conversation | 100.0 | 100 | 6/6 | $0.342 | 14 | 22.6k | 87 |
| Opus 5.5 | notebook | 100.0 | 100 | 6/6 | $0.700 | 26 | 13.9k | 128 |
| Sonnet 5.5 | conversation | 83.3 | 0 | 5/6 | $0.129 | 14 | 18.6k | 52 |
| Sonnet 5.5 | notebook | 98.3 | 90 | 6/6 | $0.271 | 20 | 12.3k | 70 |

- **Context:** on these cases the long conversation is about half the cost and faster, with the
  same Opus score. The notebook costs extra calls (writing it) and the cases are small (~20k
  tokens peak), so it doesn't pay off here. Untested: big cases (the real one has 2 x 800 KB
  PDFs that a long conversation would carry to every later email).
- **Model:** both Sonnet misses are the same arithmetic slip: volume weight with the piece
  count multiplied in twice (seed 10: 1,200,000 cm³ instead of 240,000 → 200 kg chargeable
  instead of 165; seed 11: 225 kg instead of 155). In seed 11 it then overwrote a correct
  quote with the wrong "correction", so the gate failed. Opus made no such slip in 12 runs.
- Caveats: one run per cell; our cases are easy (Opus hits the ceiling); our checker, not
  Sidecar's judge.
- Chart: `quoting/scripts/chart.py` draws score against cost as an SVG with no plotting library;
  `experiment.py` writes it next to `results.md` (`--report` redraws it free). The README copy
  is `docs/score-vs-cost.svg` (`runs/` is gitignored).

## Plan to finish (agreed 16 Dec)

1. Score-vs-cost chart. **Done.**
2. `chargeable_weight` tool (code does the volume-weight maths): **built** (`quoting/agent/weight.py`,
   12 tests; whole-kg rounding to match our cases, unrounded figure shown in the working; one
   prompt clause points at it). **Done.** Sonnet re-run (`runs/experiments/step9-weight/`):
   conversation 83.3 → 100 (6/6 gate, $0.129 → $0.135), notebook 98.3 → 100 ($0.271 → $0.282).
   Every run called the tool exactly once and both modes got the same weight per case. Sonnet now
   matches Opus on all 12 runs at ~40% of Opus's cost.
3. One more real run with the final setup (notebook + new prompt line + the tool). **Done: 95/100**, see Real run 3.
4. README + write-up. Keep `shared/` and `data/` in the repo with a README note that they belong
   to a separate, paused project. **Drafted (17 Dec):** all 9 sections in `README.md`; diagrams reworded to
   name Sidecar/LogiBench (public-ready). Waiting on your read-through.
5. Phoenix import of the finished traces (free). **Done (17 Dec):** `quoting/scripts/phoenix_import.py` rebuilds the live
   span tree from a saved case.json (4 tests). Loaded: project `logibench` (3 Harbor runs) and
   `generated` (36: step9 + step9-weight). Phoenix's own cost column uses its built-in prices
   (~33% above ours for Opus 5.5); trust `case.cost_usd`.
6. Cleanup pass, then push to a new repo. **Cleanup done (17 Dec):** code comments name LogiBench instead of
   "their server / your Mac"; prompts and tool descriptions untouched (they'd change the
   agent). Removed unused deps (pypdf, the openai extra), the duplicate chart in
   docs/diagrams/, a real-case supplier name from plans/. quoting/ and tests/ lint-clean;
   Project 2 (`shared/`, `data/`, its plan) and the superseded first plan removed from the repo
   (17 Dec: sending Project 1 on its own). Next: push to a new repo.

Diagrams of the whole system: `docs/diagrams/` (`python3 docs/diagrams/build.py`, then serve the
folder). Not committed yet.

## Open decisions (yours)

1. The opening message lists all 130 sending addresses every email (~3k tokens, ~1 cent each).
