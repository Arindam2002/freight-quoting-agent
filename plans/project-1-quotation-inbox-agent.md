# Project 1: Quotation inbox agent

> **Superseded (14 Dec 2026):** after reading Sidecar's LogiBench post, Project 1 was redesigned
> as a real-time quoting agent tested on their released task. See `project-1-design.md`.

*Plan, 14 Dec 2026. Status: about to start building. Target: finished by Tue 15 Dec.*

## In one line

An AI agent that reads a freight quote-request email thread and works out what is being shipped and who is involved. It asks the customer for anything missing, picks suitable carriers, and drafts the rate requests and the customer's quote for a person to approve.

## Why I'm building it

I'm applying for a founding backend engineer role at Sidecar, a startup that builds AI agents for freight forwarders. On our first call they asked for a couple of agent projects built on a real freight problem. They wanted to see three things my background doesn't show directly:

1. Building and running agents, not just single model calls.
2. Managing context on long, messy email threads.
3. Measuring and improving output quality over many emails.

This project mirrors their quotation workflow so each of those is shown with my own numbers. It is deliberately small: the aim is a system I can explain end to end, not a big one.

## The business problem

A freight forwarder arranges transport for goods on behalf of shippers. A typical day starts with an inbox full of quote requests:

- A shipper emails: "Can you quote 2 x 40ft containers, Shanghai to Gothenburg, ready 20 Jan?" The details are often spread over several messages. Some arrive in a PDF packing list, some are missing, and some change halfway through ("make that two 40-foot high cubes").
- Threads get forwarded and copied to colleagues, with quoted replies stacked inside each other. Someone has to work out who is the shipper, who is the consignee and who is just copied in.
- The forwarder then picks about 10 suitable carriers out of 1,000 to 2,000. Suitable means one that serves the route and the transport type, replies reliably and is priced reasonably. They email each carrier for a rate, compare the answers and send the customer a quote.

Done by hand, one request takes 30 minutes or more. Most of that time goes to reading, copying details and writing near-identical emails. Speed matters because the first reasonable quote often wins the business.

## What the agent does

```mermaid
flowchart LR
  A[New email on a thread] --> B[Classify message and find parties]
  B --> C[Extract and update shipment facts]
  C --> D{Anything missing?}
  D -- yes --> E[Draft question to shipper]
  D -- no --> F[Rank carriers]
  F --> G[Draft rate requests]
  G --> H[Draft customer quote]
  E --> J[Outbox: a person approves or edits]
  G --> J
  H --> J
```

1. **Classify each message** into one of six types: new request, more info, change, carrier quote, carrier refusal, or other.
2. **Find the parties and their roles**, such as shipper, consignee and someone only copied in.
3. **Extract the shipment details** into a fixed schema:
   - origin and destination, as standard port codes
   - transport mode
   - Incoterm, the standard trade term for who pays for which leg
   - commodity
   - weight in kg and volume in cubic metres
   - container type and count
   - ready date, with phrases like "next Friday" turned into real dates
   - special handling, such as dangerous goods or refrigeration
4. **Remember where each fact came from.** Every extracted fact points to the message that stated it. When a new email arrives, the agent updates the saved state instead of re-reading everything. This is how it handles a change of mind halfway through a thread.
5. **Ask only for what's really missing,** in a short draft question to the shipper.
6. **Rank carriers** by route, transport type, reply rate and past price. This is plain code, not AI, because it doesn't need a model, and I'll say so openly.
7. **Draft the rate requests and the customer quote.** Nothing is ever sent automatically. Every draft goes to an outbox where a person approves or edits it.

## What it's meant to prove

| Skill Sidecar asked about | Where it shows up |
|---|---|
| Building agents | The agent loop is written in plain Python, with no framework: tools, a step limit, retries when the output doesn't match the schema, and a handover to a person |
| Context management | One experiment: give the model the full thread, or a facts table plus a summary of older messages. On long threads, I plot accuracy against tokens used |
| Measuring quality | A labelled test set and accuracy per field. The agent is compared with a single model call on accuracy, cost and speed |
| Production thinking | Every step is traced: tool calls, tokens, cost and time. Nothing goes out without approval, and the system can switch between AI providers |

## Data

None of it is real customer data. All of it is synthetic or public.

- **About 40 generated email threads,** built from known facts so the right answers come for free. They include realistic mess: forwards, quoted replies, several parties, facts split across messages, a change of mind, a table in the email body, one thread in Swedish, and packing lists as simple PDFs.
- **About 10 threads written entirely by hand.** These are never used while tuning prompts, so they act as an honest check against the generator being too easy.
- **About 200 made-up carriers,** each with the routes they serve, the transport types they offer, their past rates and how often they reply.

## How it's measured

- Accuracy for each extracted field, for message types and for party roles.
- Whether each fact points to the right message.
- Whether it asks only for fields that really are missing.
- The agent against a single model call on the same threads, measured on accuracy, cost per thread and time per thread.
- The same evaluation run on OpenAI models too once I add API credit, since Sidecar uses OpenAI in production.
- An error log: the most common failures and what fixed each one.

## Tech

- **Language:** Python.
- **Models:** Anthropic and OpenAI behind one small switch. Built and tested on Anthropic; the OpenAI path is written but untested until I add API credit.
- **State:** SQLite.
- **Traces:** one JSONL file per run.
- **Outbox:** a command-line list for approving or editing drafts.
- **Code:** one repo, `freight-agents`, shared with Project 2.

## Out of scope for now

These go in the write-up as next steps:

- simulated carrier replies, and parsing those replies
- a comparison against a fixed, non-agent pipeline
- running on a locally hosted model
- fine-tuning a small model for message classification

## Deliverables

- A repo with a README containing a diagram, instructions to run it, and the results table.
- A short write-up covering the problem, the design, the numbers, and what failed and how I fixed it.
- A short demo video.

## Schedule

| When | What |
|---|---|
| Mon 14 Dec | Schema and message types, data generator, single-call baseline and its evaluation, agent loop and state |
| Tue 15 Dec | Context experiment, carrier ranking and outbox, README and write-up |

## What I'd love your view on

1. Is the business problem clear to someone outside freight?
2. Does the scope look right for two days, or is something missing or unnecessary?
3. Does "agent vs a single model call" feel like a convincing comparison, or would you want to see something else?
4. Anything that looks over-engineered or hand-wavy?
