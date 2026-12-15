# Project 2: Ops assistant with an orchestrator

*Plan, 14 Dec 2026. Status: will be shared as a working slice plus a plan. The slice targets Tue 15 Dec. The full build comes after.*

## In one line

A chat assistant for a freight forwarder's operations team. Staff ask in plain words, and an orchestrator passes each request to the right specialist agent: one for the inbox, one for documents and one for shipment records. Nothing changes in the records without a person's approval.

## Why I'm building it

This is the second project for my application to Sidecar, a startup building AI agents for freight forwarders. Project 1 shows one agent doing one job well. This one shows a different pattern: several agents with an orchestrator routing work between them. From what I've heard, Sidecar's own product is shaped this way. It's also built on a framework, LangGraph, where Project 1 uses an agent loop I wrote by hand. Together the two show that I understand what a framework does for you, and that I can use one.

At its core is document extraction, which is the work I know best.

## The business problem

A forwarder's operations staff spend their day switching between three places:

- **Email:** customers and carriers sending updates, questions and changes.
- **Documents:** commercial invoices, packing lists and bills of lading, mostly as PDFs or scans.
- **Shipment records:** the system that holds each shipment's parties, cargo, dates and status.

A simple request often touches all three. For example: "Change the consignee on shipment 214 to the address in yesterday's email." Someone has to find the email, read the address, open the record, update it and double-check. Lots of small tasks like this eat a large share of the day, and copying by hand introduces errors.

## What the assistant does

```mermaid
flowchart LR
  U[Chat] --> O{Orchestrator}
  O --> I[Inbox agent]
  O --> D[Document agent]
  O --> S[Shipment agent]
  I --> O
  D --> O
  S --> P[Approval]
  P --> R[(Shipment records)]
  O --> U
```

- **Chat:** people ask in plain words. "What's in the packing list on shipment 214?" or "Change the consignee on 214 to the address in yesterday's email."
- **Orchestrator:** works out what is being asked and picks the right helper. It chains helpers when needed: find the email, extract the address, then update the record. If the request is unclear, it asks.
- **Inbox agent:** searches and reads email threads, classifies messages and finds the parties. It's reused from Project 1.
- **Document agent:** pulls fields from invoices and packing lists, whether PDFs or images, into a fixed schema.
- **Shipment agent:** reads and changes shipment records through a small API. Every change pauses for a person's approval. Every update is keyed, so a retry can't apply it twice.
- **Memory:** each chat is saved, so a conversation can resume, and an approval that's waiting survives a restart.

## What it's meant to prove

| Skill | Where it shows up |
|---|---|
| Multi-agent design | An orchestrator that routes to, and chains, specialist agents |
| Using a framework well | LangGraph: the orchestrator is a parent graph and each helper is a subgraph, approvals use `interrupt`, and saved chats use a checkpointer |
| Safety on real data | No record change without approval, and updates that are safe to retry |
| Measuring quality | Routing accuracy, accuracy for each helper and end-to-end success, with cost and time |

## Scope

**Working slice, to share by Tue 15 Dec:**

- The orchestrator, with two helpers: the inbox agent (from Project 1) and the document agent.
- One approval step: a shipment record change pauses until a person approves it.
- A small routing evaluation: about 30 chat requests, each labelled with the right helper.

**Full version, the plan for after:**

- The complete shipment agent, with its own API and safe retries.
- Chaining several helpers in one request.
- The Project 1 quotation agent as a fourth helper, so "quote this request" works from the chat and the two projects become one story.
- A fuller evaluation set of about 100 requests, including vague ones and ones that need two helpers.

## Data

All of it is synthetic or public. None of it is real customer data.

- The email threads from Project 1, now with attachments: about 100 invoices and packing lists generated from templates, so the right answers are known.
- A small shipment table with a few hundred shipments.
- Labelled chat requests for the routing evaluation.

## How it's measured

- **Routing:** how often the orchestrator picks the right helper or chain.
- **Each helper:** field accuracy for documents, classification accuracy for the inbox, and the right record change for shipments.
- **End to end:** the share of requests completed correctly, with steps, tokens, cost and time.
- **Safety:** no record change without approval, and sensible behaviour when a request can't be handled.

## Tech

- **Language:** Python, with LangGraph.
- **Models:** Anthropic and OpenAI behind the same switch as Project 1. Documents are read with a vision-capable model.
- **Database:** SQLite for the shipment table and the saved chats.
- **Code:** the same `freight-agents` repo as Project 1. The data generator, provider switch, tracing and evaluation code are shared between the two projects.

## Deliverables

- The working slice in the repo, plus a README section with the design, the routing results and the plan for the full version.

## What I'd love your view on

1. Is it clear why this needs several agents and an orchestrator, rather than one agent with many tools?
2. Is a working slice plus a clear plan a good way to present an unfinished project, or would you rather show only a design?
3. Which part of the full version would you build first?
4. Anything that seems unclear, over-built or missing?
