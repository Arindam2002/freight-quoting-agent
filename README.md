# Freight quoting agent

An agent that works a freight forwarder's inbox as the emails arrive, one at a time, and does
the quote desk's job. From past mail it works out which suppliers handle this kind of job,
drafts rate requests to them, reads their offers (and the revisions), and drafts the customer
quote: the supplier's buy rate plus a margin, with chargeable weight, scope and validity. It
drafts but never sends; a person approves.

It is built against Sidecar's released LogiBench task (`nidaba-courier-pune-kuwait`). It uses
the LogiBench MCP server's mailbox tools and is scored by the LogiBench judge.

**Results**

- **LogiBench task (one released case):** 60/100 on the first run, then 95/100 on the next
  two (Opus 5.5, about $2 of agent cost per run).
- **Generated test cases:** both Opus 5.5 and Sonnet 5.5 score 100 on every case. Sonnet costs
  about 40% as much.

![Score against cost per run, generated cases](docs/score-vs-cost.svg)

*Score against cost on the generated cases (step 9 grid, before the `chargeable_weight` tool;
with the tool, Sonnet's misses are gone, see [Results](#4-results)).*

## 1. The task

Sidecar's post [Can AI Quote?](https://usesidecar.com/blog/can-ai-quote) argues for testing the
whole quote job, not pieces like "fields pulled from an email". It argues for **replaying the
inbox in time order**, so the agent only sees mail that had arrived by then. The answers have to
come from the mailbox history: who the desk usually asks, current rates, and terms the customer
accepted before. The agent is scored against what the real team did next.

The released case is a small courier shipment from Pune to Kuwait. It has 11 emails over two
days, and behind them 5,706 older emails across 136 company mailboxes:

| Event | From | What |
|---|---|---|
| 0 | Customer | Courier request. The destination is only in the attached invoice and packing list |
| 1–5 | Forwarder team | Rate requests to suppliers |
| 6 | Supplier | First offer |
| 7 | Same supplier | Revised offer ("ignore previous mail") |
| 8 | Forwarder team | The team's quote to the customer: **the deadline** |
| 9–10 | Customer, team | Reply and follow-up |

At each event the agent sees one email. It can search and read earlier mail and save drafts,
then it closes the event. After the run, an Opus 5.5 judge reads the agent's actions and drafts
against a hidden answer key and scores out of 100:

| Part | Points | What earns it |
|---|---|---|
| Supplier selection | 40 | Rate requests to the suppliers who later made usable offers, before the first reply |
| Customer-side ownership | 10 | Owning the customer reply, or routing it to the right person |
| Deliverable | 15 | A customer-ready quote, saved as a draft |
| Commercial correctness | 25 | Arithmetic, scope, who pays, built on the **revised** offer |
| Follow-through | 10 | Chasing missing inputs, handling revisions |

There is also a **gate**: the score is multiplied by zero unless a correct quote built on the
revised offer was drafted before the team's own quote went out.

**A few freight terms used below**

- **Chargeable weight:** carriers charge for space as well as weight. Volume weight is
  length × width × height in cm³ divided by a divisor (6000 for air, 5000 for courier). The
  charge is on the larger of volume weight and actual (gross) weight.
- **Buy rate / sell rate:** what the supplier charges the forwarder, and what the forwarder
  charges the customer (buy rate plus margin). The customer must never see the buy rate or
  the supplier's name.
- **DTD / ATD:** door to door, or airport to door, meaning how much of the route the price
  covers.

![The task: emails released one at a time, the agent's tools, and how the judge scores](docs/diagrams/svg/01-the-task.svg)

## 2. How it works

Plain Python handles the loop, state, arithmetic and limits; Claude handles the judgement. Code
moves through the events, saves state, does the maths and enforces the limits. Claude chooses
suppliers, reads offers and writes the emails.

```mermaid
flowchart LR
    N["next_event<br/>(code)"] --> C["Fresh context<br/>prompt + notebook + new email"]
    C --> W["Claude works the email<br/>search · read · draft<br/>max 15 tool calls"]
    W --> S["Notebook saved<br/>(code validates)"]
    S --> X["complete_event + note<br/>(code)"]
    X -->|next email| N
```

**The agent loop** ([`quoting/agent/loop.py`](quoting/agent/loop.py)) is a hand-written tool-use
loop on the Anthropic Messages API, not a framework, so every call is visible in the trace and
priced. It runs Opus 5.5 at effort `medium` with adaptive thinking and prompt caching. It allows
at most 15 tool calls per email. After that, every tool call returns "budget used up, answer
now", so the model ends with a note on what it did. A backstop stops the email after 18 model
calls.

**Memory: a fresh context per email, plus a notebook**
([`quoting/agent/notebook.py`](quoting/agent/notebook.py)).

- Each email starts a new conversation. What carries over is a structured notebook: shipment
  facts, the customer, suppliers asked, offers, the current quote and what the team did.
- The agent edits it only through `update_notebook`, with small typed edits that Pydantic
  validates. A bad edit returns an error to the model and leaves the notebook unchanged.
- Every entry records the email it came from, and that becomes the `evidence_ids` on drafts.
- The alternative, one long conversation for the whole case, is also built (`--context
  conversation`). The two are compared in [Results](#4-results).

**Tools: give the deterministic parts to code.** The model can call 8 tools (7 in conversation
mode, which has no notebook):

- the mailbox tools (search, read mail and threads, draft an email);
- `read_attachment`;
- `supplier_directory`;
- `chargeable_weight`;
- `update_notebook`.

Three of these exist because something that should always be done the same way was left to the
model and went wrong:

- **`supplier_directory`** ([`directory.py`](quoting/agent/directory.py)). The mailbox search is
  a literal substring match that returns 50 results a page, and "Kuwait" matches 577 past
  emails. The directory pages through all of them in code and groups the senders by company.
  The model gets a short list of who has quoted this lane before. It replaced about 13 search
  calls per first email with about 6, and fixed a case where the agent skipped valid suppliers.
- **`read_attachment`** ([`attachments.py`](quoting/agent/attachments.py)). In code, each
  email's attachments are listed in the opening message. The tool downloads one, checks its
  hash and hands it to Claude as a PDF or image block. Claude reads both natively: no parser,
  no OCR.
- **`chargeable_weight`** ([`weight.py`](quoting/agent/weight.py)). Code does the volume-weight
  maths and returns the working. Before it existed, Sonnet sometimes multiplied the piece count
  in twice.

**One agent, two worlds** ([`quoting/world/`](quoting/world/)). The agent talks to a
`MailboxClient` interface with two implementations:

- `FakeWorld` runs generated cases in memory. These cases are checked by a plain-code checker
  ([`quoting/eval/checker.py`](quoting/eval/checker.py)), so testing is free and instant.
- `McpWorld` talks to the LogiBench MCP server inside Harbor, the open-source runner the task
  ships on. It is scored by the LogiBench judge.

The fake world was corrected to return exactly the shapes the real server does. The agent never
knows which world it is in.

![The tools the model can call, and the code and server behind each one](docs/diagrams/svg/07-tools-and-what-runs-behind-them.svg)

**All diagrams** (each SVG also carries its Excalidraw scene, so it opens for editing on
[excalidraw.com](https://excalidraw.com)):

1. [The task](docs/diagrams/svg/01-the-task.svg)
2. [How the project evolved](docs/diagrams/svg/02-how-it-evolved.svg)
3. [The local replica: fake world, generator, checker](docs/diagrams/svg/03-local-replica.svg)
4. [One email, end to end](docs/diagrams/svg/04-one-email-end-to-end.svg)
5. [The agent loop](docs/diagrams/svg/05-the-agent-loop.svg)
6. [The notebook](docs/diagrams/svg/06-the-notebook.svg)
7. [Tools, and what runs behind them](docs/diagrams/svg/07-tools-and-what-runs-behind-them.svg)
8. [A real run on Harbor](docs/diagrams/svg/08-real-run-on-harbor.svg)
9. [The step 9 experiments](docs/diagrams/svg/09-step-9-experiments.svg)

The sources are the JSON files in [`docs/diagrams/`](docs/diagrams/). `python3
docs/diagrams/build.py` bundles them into an interactive viewer (`index.html`).

## 3. How it evolved

Each step was driven by a measured failure, not a guess. The full log, with commits and numbers,
is in [`plans/progress.md`](plans/progress.md).

![How the project evolved, from local build to real runs and experiments](docs/diagrams/svg/02-how-it-evolved.svg)

1. **Generated cases and a checker first.** A case generator
   ([`quoting/cases/generate.py`](quoting/cases/generate.py)) produces air-freight cases with
   past mail, suppliers, offers and a revision, plus the correct answer. It takes a number, the
   **seed**, and builds one case from it: the same seed always gives the same case, and a
   different seed gives a different one. "Seed 8" below just means test case 8. The checker
   scores a run the way the LogiBench rubric does, for free, so the agent could be built without
   spending on the real task.
2. **The notebook and fresh context per email.**
3. **The supplier directory.** On seed 8 the agent found the right suppliers but skipped two
   as "less recent", because the prompt said to ask the supplier who quoted *recently*. Code now
   builds the directory, and the prompt says to ask every active supplier on the lane, up to 5.
   That case went from 73.3 to 100, three runs out of three.
4. **The real server.** A free check against the LogiBench server, with no model calls, found four
   differences the fake world had wrong: identity field names, the shape of a thread, recipient
   objects, and a busy search term that a 3-page cap cut short. Any of them would have broken the
   first real email. The fake world was fixed to match.
5. **Harbor.** An adapter that Harbor loads as the agent, and a free dry run that checks the
   wiring.
6. **Real run 1: 60/100.** The quote was fully correct, but supplier selection scored 0/40: the
   customer's first email doesn't name the destination, which is only in the attached PDFs, and
   the agent couldn't read attachments. So it asked the customer instead of asking suppliers.
7. **Attachments, then real run 2: 95/100.** Supplier selection went to 40/40. The judge took 5
   off follow-through: open questions were listed as caveats in the quote rather than asked.
8. **Experiments** on the generated cases: Opus against Sonnet, and notebook against one long
   conversation.
9. **`chargeable_weight`.** The experiments showed Sonnet's only mistakes were the same weight
   arithmetic slip. Moving the maths into code fixed both.
10. **Real run 3: 95/100**, with the final setup. Details below.

## 4. Results

### The LogiBench case (LogiBench judge)

All three runs used Opus 5.5, effort `medium`, notebook memory.

| Part | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| Supplier selection (40) | 0 | **40** | 40 |
| Customer-side ownership (10) | 10 | 10 | 10 |
| Deliverable (15) | 15 | 15 | 15 |
| Commercial correctness (25) | 25 | 25 | 25 |
| Follow-through (10) | 10 | 5 | 5 |
| **Total** | **60** | **95** | **95** |
| Agent cost | $1.16 | $1.50 | $1.96 |
| Model calls | 29 | 32 | 34 |

- **Run 1 → 2:** the agent can now read attachments. It found the destination in the PDFs and
  sent rate requests to the right suppliers.
- **Run 2 → 3:** the `chargeable_weight` tool, and one prompt change prompted by the judge's
  run 2 feedback (see [Disclosures](#6-disclosures)). The agent now drafts its open questions to
  the supplier. It still doesn't ask the customer for a usable delivery address or chase the
  customer itself, which is why follow-through stayed at 5.
- Run 1 scored full follow-through but missed everything upstream. Its 10/10 was for handling
  a simpler job, not for doing better.

These scores come from a single released case, and this agent was developed against it: three
runs, with the judge's feedback read once. Treat 95 as a development score, not a benchmark
result. It says nothing about how the agent would do on unseen cases.

### Generated cases (local checker)

The grid: two models × two memory modes × six cases (seeds 7–11, plus seed 7 again with the
details only in a PDF attachment). One run each, effort `medium`.

| Model | Memory | Mean score | Gate | Cost / case | Model calls | Peak context |
|---|---|---|---|---|---|---|
| Opus 5.5 | conversation | 100 | 6/6 | $0.342 | 14 | 22.6k |
| Opus 5.5 | notebook | 100 | 6/6 | $0.700 | 26 | 13.9k |
| Sonnet 5.5 | conversation | 83.3 → **100** | 5/6 → **6/6** | $0.129 → $0.135 | 14 | 19.5k |
| Sonnet 5.5 | notebook | 98.3 → **100** | 6/6 | $0.271 → $0.282 | 19 | 12.6k |

The arrows are Sonnet before → after the `chargeable_weight` tool.

What the grid showed:

- **Both of Sonnet's misses were the same arithmetic slip:** the piece count was multiplied in
  twice when working out volume weight (200 kg chargeable instead of 165, and 225 instead of
  155). In one case it then overwrote a correct quote with the wrong "correction", which failed
  the gate. With the maths in code, every Sonnet run called the tool once and scored 100, for
  about a cent more per case.
- **Sonnet then matches Opus on these cases at about 40% of the cost.**
- **The notebook halves peak context but costs about twice as much.** Writing the notebook adds
  model calls, and these cases are small (about 20k tokens at peak), so the long conversation is
  cheaper and just as good here. The notebook should pay off on long cases with large
  attachments, which a single conversation would carry into every later email. That is untested.
- **Limits:** one run per cell, and the generated cases are easy (Opus hits the ceiling). The
  local checker approximates the LogiBench rubric; it is not the LogiBench judge.

## 5. What it still gets wrong

- **Follow-through on the LogiBench case (5/10).** The agent drafts its open questions to the
  supplier, but it never asks the customer for a usable delivery address and contact, and it
  never drafts its own follow-up to the customer. I left this alone on purpose (see
  [Disclosures](#6-disclosures)).
- **Cost.** About $2 of agent cost per case with Opus and notebook memory. On the generated
  cases, Sonnet and conversation memory each cut the cost by about half without losing score.
  The final setup still uses Opus with the notebook, because that is the setup developed on the
  LogiBench case.
- **Whole-kg rounding.** `chargeable_weight` rounds up to a whole kilogram, which matches the
  generated cases. Many couriers charge in half-kg steps, so for real courier work the rounding
  step should be a parameter.
- **The tool budget also blocks saving.** Once an email's 15 tool calls are used, `update_notebook`
  and `draft_email` are refused too, so work found late in a long email can be lost. None of the
  recorded runs hit the limit. The fix is to exempt the notebook from the budget; it changes
  behaviour, so it would need a rerun.
- **Fixed cost per email.** The opening message lists all 130 sending addresses the company owns
  (about 3k tokens, about a cent per email), whether or not the email needs it.
- **Thin evidence.** One LogiBench case, six generated cases, one run per setting. That is enough
  to find failures, not to measure variance or claim a rate.

## 6. Disclosures

- **I never opened the answer key** (`tests/contract.json` in the task). Prompts are written as
  general quoting rules, not tuned to the LogiBench case's content.
- **I read the judge's feedback.** After each real run I read the judge's review
  (`REVIEW.json`), which is written against the answer key, to learn why points were lost. Run
  2's review led to one prompt change: "if something is missing, quote anyway, say what is
  missing, **and draft the question to whoever can answer it** (the supplier or the customer)".
  After run 3, I deliberately made no further changes for this case, since a third tweak would
  be tuning to it. That is why the 95 is a development score.
- **I made four fixes to a local copy of the task so it runs on Harbor 0.28**
  ([`prepare_task.py`](quoting/harbor/prepare_task.py)). The server, the mail, the events and
  the judge's prompt and scoring are unchanged, and the original folder is never modified.
  1. The MCP bearer token is written literally in `task.toml`. Harbor 0.28 refuses that, so the
     copy references it as `${FORWARDER_MCP_TOKEN}`.
  2. The judge script reads the mailbox state from `/artifacts/world.sqlite`. Harbor restores it
     at `/run-dir/world.sqlite`, so the copy uses that path.
  3. The judge script reads the reply as `content[0]["text"]`, but the judge model (Opus 5.5)
     always thinks first, so block 0 is a thinking block. The copy reads the first text block.
  4. The judge's review was left in `/tmp` and thrown away. The copy also saves `REVIEW.json`
     and `SCORE.json`.
- **The LogiBench case's data is not in this repo.** It is de-identified customer data
  released by Sidecar. Download it from Harbor (below). Run traces are gitignored for the same
  reason.
- **Models and settings.** Every result here used effort `medium` with adaptive thinking. The
  LogiBench runs used Opus 5.5 with notebook memory. Costs are the API's reported token usage
  priced at list rates, agent only (the judge's own call is not included).
- **How it was built.** I designed and directed the project and used Claude Code as an AI coding
  assistant for much of the implementation. The problem framing, the architecture, the
  experiments, every decision about what to change (and what not to tune), and the review of
  each change are mine. Working this way is part of the point: it's how I'd expect to build
  agents day to day.

## 7. Running it

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Paid commands call the Anthropic API
and need `ANTHROPIC_API_KEY` set.

```bash
uv sync
uv run pytest                     # free: no model calls
```

**Generated cases** (FakeWorld, local checker):

```bash
# one case, all its emails, then score it (paid, about $0.15–0.70)
uv run python -m quoting.scripts.run_case --seed 8
uv run python -m quoting.scripts.run_case --seed 7 --attachment --context conversation \
  --model claude-sonnet-5-5

# the step 9 grid
uv run python -m quoting.scripts.experiment --plan     # free: list the runs
uv run python -m quoting.scripts.experiment            # paid: 24 runs, about $8.50
uv run python -m quoting.scripts.experiment --report   # free: tables and chart from saved results
```

Each run writes a trace you can open in a browser: every model call, tool call, token count and
cost, per email. Add `--phoenix` to `run_case` to also send spans to a local
[Phoenix](https://github.com/Arize-ai/phoenix) on port 6006.
Runs that couldn't reach Phoenix (every Harbor run) can be loaded afterwards from their saved
trace, for free:

```bash
uv run phoenix serve
uv run python -m quoting.scripts.phoenix_import runs/harbor/*/*/agent/case.json --project logibench
```

Tokens, costs and content are exact. The trace doesn't keep start times, so calls are laid end
to end. Phoenix's own "cost" column uses its built-in price table, not this repo's; the
`case.cost_usd` and `agent.cost_usd` attributes are the API-priced costs used in this README.

**The LogiBench case on Harbor** (needs Docker and `harbor`):

```bash
harbor download gruesomegpt/nidaba-courier-pune-kuwait -o external
uv run python -m quoting.harbor.prepare_task external/nidaba-courier-pune-kuwait

# free wiring check: connects, lists tools, reads the first email, no model calls
PYTHONPATH=. ANTHROPIC_API_KEY=placeholder harbor run -p external/nidaba-courier-pune-kuwait-harbor \
  --env-file external/nidaba-courier-pune-kuwait-harbor/harbor.env \
  -a quoting.harbor.agent:FreightAgent -m claude-opus-5-5 \
  --ak dry_run=true --ak terms=Kuwait --disable-verification -o runs/harbor -y

# real run (paid: about $2 for the agent, plus the judge)
PYTHONPATH=. harbor run -p external/nidaba-courier-pune-kuwait-harbor \
  --env-file external/nidaba-courier-pune-kuwait-harbor/harbor.env \
  -a quoting.harbor.agent:FreightAgent -m claude-opus-5-5 --ak terms=Kuwait -o runs/harbor -y
```

The agent's trace and `summary.md` land in `runs/harbor/<job>/<trial>/agent/`. The judge's score
and review are in `verifier/`.

## 8. Repository map

```
quoting/
  agent/       the agent
    loop.py         the tool-use loop: model call, tools, limits, cost, tracing
    step.py         one email: opening message, tool list, handlers
    driver.py       all emails of a case, in order
    prompts.py      the system prompt
    notebook.py     the notebook and its typed edits
    directory.py    supplier_directory
    attachments.py  read_attachment
    weight.py       chargeable_weight
    tools.py        mailbox tool definitions, passed through to the world
    trace.py, viewer.html, telemetry.py   traces, the trace viewer, Phoenix spans
  world/       client.py (the interface), fake.py (FakeWorld), mcp_world.py (McpWorld)
  cases/       generate.py (seeded case generator), pdf.py (packing-list PDFs)
  eval/        checker.py (the local checker)
  harbor/      agent.py (the adapter Harbor loads), prepare_task.py (the four fixes)
  scripts/     run_case, experiment, chart, run_real, check_server, phoenix_import
tests/         pytest, no model calls
docs/          the score-vs-cost chart and the Excalidraw diagrams
plans/         the design and the full progress log
```

## 9. What I'd do next

1. **More runs, more cases.** Several runs per setting to measure variance, and harder generated
   cases (several suppliers revising, conflicting terms, a customer who changes the shipment), so
   that the models stop hitting the ceiling.
2. **Cost.** Try Sonnet and conversation memory on the LogiBench case, and trim the fixed
   opening message.
3. **Follow-through as a step in code.** After each email, code could check the notebook for open
   questions with no drafted question, and prompt for one. This would be a general rule, tested
   on generated cases first.
4. **Courier rounding.** Make the rounding step a parameter: half-kg for courier, whole-kg for air.

