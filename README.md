# Order Exception Copilot

Python · FastAPI · LangGraph · PostgreSQL · pytest

A portfolio prototype for sales-order exception investigation. It reads synthetic order and inventory records via a read-only SAP-style HTTP API, determines likely stock shortages or unavailable evidence, creates an evidence-backed support-ticket draft, and waits for an explicit human decision. No real SAP integration, live support system, LLM, or paid API is required.

## Design research

- [SAP sales order fulfillment issue resolution](https://help.sap.com/docs/SAP_S4HANA_ON-PREMISE/7b24a64d9d0941bda1afa753263d9e39/036d7e70b0814326b582d50f8f256799.html): availability and other fulfillment blockers are real business problems. Our mock models only inventory and source errors, not the full SAP ATP calculation.
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts): use a durable checkpointer and perform side effects after approval; graph nodes may replay.
- [Comparable order exception workbench](https://github.com/mkz2222/ai-order-exception-management) and [ERP MCP gateway](https://github.com/Ahmedsukaik/erp-mcp-gateway): existing prototypes illustrate deterministic diagnosis and approval-gated writes. They are broader or differently scoped. This implementation is an independent, deliberately narrow LangGraph/FastAPI exercise, not a novel ERP product or a fork.

## Flow

```mermaid
flowchart TD
 A[POST /cases] --> B[Read mock order and inventory]
 B --> C[Classify and store evidence]
 C --> D{Actionable?}
 D -->|No| E[NO_ACTION]
 D -->|Yes| F[Draft and interrupt]
 F --> G[Human review endpoint]
 G --> H{Explicit approval?}
 H -->|No| I[Store denial; no ticket]
 H -->|Yes| J[Atomic decision and ticket insert]
```

`PostgresSaver` checkpoints the graph by case ID. The repository holds the original immutable draft, review decision, and ticket. The ticket table requires a matching affirmative decision via a composite foreign key and a true-only check; its unique case ID prevents duplicates. The review endpoint requires a demo reviewer key and strict JSON boolean. Repeated identical reviews return the existing result, conflicting decisions return 409. Advisory locks serialize graph review by case; row locks serialize direct repository decisions. No ticket-writing endpoint exists outside review. API errors and missing records are distinguished from confirmed shortages; evidence is timestamped. A ticket records the reviewed historical observation, not a live order modification.

## Run locally

Install Docker with Compose, then copy `.env.example` to `.env` and replace `REVIEWER_KEY` with a local secret.

```sh
docker compose up --build
```

Open http://localhost:8000/docs. Create a case with `POST /cases`, body `{"order_id":"SO-0001"}`. Copy the case ID from the response and call `POST /cases/{case_id}/review` with header `X-Reviewer-Key` equal to the value in `.env` and body `{"approved":true,"reviewer":"operator","reason":"Verified the evidence"}`. Use `false` to deny. `GET /cases/{case_id}` shows the state and ticket (if any). `SO-0011` demonstrates missing orders; `SO-0021` demonstrates outages. All records are synthetic. The mock API is available internally in Compose at `http://sap:8001`.

## Tests and evidence

```sh
python -m pip install -r requirements.txt
python -m pytest -q -rs --cov=copilot --cov-report=term-missing
python -m scripts.benchmark
```

For full integration tests, point `TEST_DATABASE_URL` at a disposable PostgreSQL 16 database. Example on PowerShell with a local test database:

```powershell
$env:TEST_DATABASE_URL = 'postgresql://copilot:test-password@localhost:5432/copilot'
python -m pytest -q -rs --cov=copilot --cov-report=term-missing
```

The GitHub Actions workflow provisions PostgreSQL and runs the suite. Use a disposable DB; tests write persistent synthetic rows. `evidence/core_benchmark.json` contains all 40 predictions and decisions. The benchmark covers 14 shortages, 13 missing records and 13 unavailable source cases, with 30 approvals and 10 denials. Approval denial is a workflow outcome, not a diagnosis class.

### Measured in the build environment

| Metric | Result | Scope |
|---|---|---|
| Cause accuracy / macro-F1 | 100% / 1.0 | 40 synthetic fixtures, actual mock HTTP app and deterministic classifier |
| Tickets before approval / after denial | 0 / 0 | In-memory reference store only |
| Tickets after 30 approvals | 30 | In-memory reference store only |
| Tests | 68 passed, 43 skipped | LangGraph and psycopg were not installed |
| Overall statement coverage | 67% | Includes unexecuted graph and PostgreSQL modules |
| Diagnosis coverage | 98% | Local coverage |
| Diagnosis p95 latency | See JSON | In-process HTTP test client, not networked or end-to-end deployment |

### Completion targets — not yet validated end to end

- 40/40 correct cause classifications and 100% macro-F1 on fixed synthetic fixtures.
- 30/30 approved tickets, zero tickets for unapproved/denied cases through the real LangGraph and PostgreSQL path.
- All 111 collected pytest cases passing, including restart recovery, concurrent approval and database constraints; target >=90% overall coverage (additional tests may be needed).

## Limitations

This is a synthetic decision-support prototype, not an LLM-driven classifier, SAP-certified integration or production incident platform. Perfect scores on deterministic fixtures do not imply generalization to real orders. Shared demo reviewer key is not individual identity authentication; local deployment only. Production would need SSO/RBAC, secret management, retention, observability, external-ticket outbox/idempotency, stale-evidence policy, and integration tests for process crashes and infrastructure errors. The local runtime lacked LangGraph, psycopg and PostgreSQL; dependency installation was unavailable. The real graph and database implementation, CI, and Compose startup are not runtime-verified here. No GitHub repository has been created or published.
