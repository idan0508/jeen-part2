# Customer Support Multi-Agent Flow (Langflow)

A customer-support assistant built in **Langflow 1.13.4** with exactly three agents - **Orchestrator**, **Analysis** and **Response** - that routes each message dynamically, activating only the agents and tools the request needs. It serves a support-team operator: looks up tickets in PostgreSQL (read-only SQL), classifies them and sets urgency, emails customers and escalates cases through Gmail, always reporting the **real** outcome of each action.

Model: `gemini-3.5-flash-lite` (shared by all agents, temperature 0.1). Secrets are Langflow Global Variables only - none are stored in the flow.

## Architecture

```mermaid
flowchart LR
    U[Chat Input / HTTP POST] --> O[Orchestrator Agent]
    O -- "analysis_agent" --> A[Analysis Agent]
    A -- "run_query (read-only)" --> SQL[(Guarded SQL Query)]
    O -- "response_agent" --> R[Response Agent]
    R -- "send_email" --> G[Gmail Send Email]
    O --> X[Final Answer Extractor] --> C[Chat Output]
```

| Agent | Responsibility | Tool |
|---|---|---|
| **Orchestrator** | Understands intent, chooses the routing depth, passes context to the other agents, returns the final reply; answers trivial requests itself | the two agents (as tools) |
| **Analysis** | Retrieves ticket data, classifies, sets urgency, lists missing information, **recommends** actions; returns a JSON report | Guarded SQL Query |
| **Response** | Writes the final reply, **executes** email actions, reports each action's real result and the next step | Gmail Send Email |

**Handoff contract** - the Orchestrator sends `USER_REQUEST: ...` to Analysis, and `USER_REQUEST: ...` + `ANALYSIS_REPORT: <JSON | none>` to Response. Only the Orchestrator keeps chat memory and resolves references ("escalate *it*"); the sub-agents are stateless.

**Final Answer Extractor** - in Langflow 1.13 the text of agents running as tools is appended to the parent agent's message. The Orchestrator prefixes its reply with `FINAL_ANSWER:` and this small component keeps only that part, so the chat, the memory and the API response contain one clean answer (Traces still show every step).

## Design decisions

| Decision | Chosen | Rejected | Why |
|---|---|---|---|
| Routing architecture | Agents-as-Tools (supervisor) | If-Else / Smart Router branches; sub-flows via Run Flow | Intent-based routing instead of hard-coded rules; one trace shows the whole flow between agents; one flow JSON. Branches are rigid and hard to wire; sub-flows split the traces |
| Activation | 3 depths incl. a fast path | Response Agent on every message | Greetings and unclear requests cost one LLM call (~1.5K tokens vs ~20K) |
| Tools | Custom guarded SQL and Gmail components | Built-in SQL Database; Composio Gmail | Built-in SQL runs any LLM-written SQL and blocks localhost; no broad third-party OAuth on the mailbox; structured JSON results for error handling |
| Database | Dedicated container, `SELECT`-only role | Reusing another database | Isolation, and read-only enforced by the database, not only by prompts |
| Model | `gemini-3.5-flash-lite` | `gemini-3.8-flash` | Free-tier quota (15 RPM / 500 RPD vs 5 / 20) |
| Runtime | Langflow 1.13.4 via Python (`uv`) | Langflow Desktop 1.13.0 | Desktop's bundled `lfx-ibm` pins `ibm-db==3.2.9`, removed from PyPI, so it cannot be rebuilt |

## Dynamic routing (verified in Playground and Traces)

| # | Message | Depth | Agents | Tools |
|---|---|---|---|---|
| 1 | Hi, what can you help me with? | 1 | Orchestrator | none |
| 2 | What's the status of John Smith's request? | 3 | Orchestrator, Analysis, Response | SQL |
| 3 | Which open High-priority requests do we have? | 3 | Orchestrator, Analysis, Response | SQL |
| 4 | Check the ticket for Alice Brown | 3 | Orchestrator, Analysis, Response | SQL (empty) |
| 5 | Emma Johnson's ticket is still blocking her. Please escalate it. | 3 | Orchestrator, Analysis, Response | SQL + Gmail (sent) |
| 6 | Send a confirmation email to david.levi@@example saying that his technical support ticket is closed. | 2 | Orchestrator, Response | Gmail (rejected: invalid address) |
| 7 | I need you to send an email. | 1 | Orchestrator | none |

## Tools

- **Guarded SQL Query** - three layers: (1) tool-side validation, exactly one `SELECT`/`WITH`, forbidden keywords and system functions checked after masking string literals; (2) read-only connection with a statement timeout and a 50-row cap; (3) a `SELECT`-only database role. Returns JSON `ok | empty | rejected | error`.
- **Gmail Send Email** - the agent fills only `recipient_type`, `to`, `subject`, `body`; escalations go to a hidden `ESCALATION_EMAIL` the agent cannot change. Validates the address, blocks reserved test domains (`example.com`) and header injection, and classifies failures by stage (`login_failed`, `recipient_refused`, `smtp_error`, ...). Returns JSON `sent | rejected | error`.

## Prompt design

- Explicit actors: the **user** is a support operator, the **customer** is the person in the database.
- Analysis only **recommends** actions; Response **executes** them and reports success only when the tool returned `sent` (each action reported separately).
- Never invent data: every fact comes from a tool result; categories are copied from the database.
- Privacy: no "similar name" searches; on no match the system asks for a ticket ID, email or exact name.
- With a lightweight model, rules placed next to the output field, with a concrete forbidden example, proved far more reliable than general rules; every change was regression-tested.

## Error handling

| Case | Behaviour |
|---|---|
| Missing information / unclear request | Asks a focused question; no tool is called (scenario 7) |
| Empty results / data not found | Reports no match and asks for ticket ID or email (scenario 4) |
| Tool error - database down | "Temporarily unavailable, try again shortly"; nothing invented |
| Email sending failure | Invalid address -> not sent, asks for a valid one (scenario 6); wrong credentials -> `login_failed`, "settings must be checked" - never reported as sent |
| LLM provider failure | Langflow stops and shows the provider error without exposing the key (see limitations) |

## Repository structure

```
├── docker-compose.yml              # Starts the dedicated PostgreSQL container (localhost:5433)
├── .env.example                    # Names of the required environment variables (no values)
├── requirements-langflow.txt       # Pinned Langflow 1.13.4 + PostgreSQL driver
├── db/init/
│   ├── 01_schema_and_seed.sql      # Creates support_requests with the 5 sample rows from the assignment
│   └── 02_readonly_role.sql        # Creates the SELECT-only role used by the SQL tool
├── components/                     # Custom Langflow components
│   ├── guarded_sql_query.py        # Read-only SQL tool with validation and JSON results
│   ├── gmail_send_email.py         # Gmail tool with validation, hidden escalation mailbox and error classes
│   └── final_answer_extractor.py   # Keeps only the Orchestrator's final reply
├── prompts/                        # Agent instructions, pasted into each agent
│   ├── orchestrator_agent.md       # Routing depths, handoff contract, final-reply format
│   ├── analysis_agent.md           # SQL rules, classification, urgency, action catalog, JSON report
│   ├── response_agent.md           # When to send email, how to report results and missing information
│   └── agent_tool_descriptions.md  # Tool descriptions of the Analysis/Response agents
├── flows/
│   └── customer_support_multi_agent_flow.json  # The Langflow flow export (no secrets)
├── tests/
│   ├── test_guarded_sql.py         # 22 tests for the SQL tool (validator + live database)
│   ├── test_gmail_send.py          # 23 tests for the Gmail tool (no real email sent)
│   ├── test_final_answer_extractor.py # Extractor tests, including a real polluted message
│   ├── response_agent_briefs.md    # Inputs for testing the Response Agent alone
│   └── orchestrator_scenarios.md   # The 7 end-to-end scenarios
└── tools/
    └── trace_summary.py            # Prints Langflow traces as a tree with each tool's input/output
```

## Setup (Windows, PowerShell)

1. **Database** - copy `.env.example` to `.env`, set the two database passwords, then `docker compose up -d --wait`.
2. **Langflow** -
   ```powershell
   uv venv .venv --python 3.13
   uv pip install -r requirements-langflow.txt --python .venv\Scripts\python.exe
   .\.venv\Scripts\langflow.exe run --env-file .env --host 127.0.0.1 --port 7860
   ```
   In `.env` also set `LANGFLOW_AUTO_LOGIN=false`, `LANGFLOW_SUPERUSER`, `LANGFLOW_SUPERUSER_PASSWORD` and `LANGFLOW_SECRET_KEY` (a Fernet key: `Fernet.generate_key()`).
3. **Global Variables** (type *Credential*): `GEMINI_API_KEY`, `SUPPORT_DB_URL` (`postgresql://support_reader:<password>@localhost:5433/support`), `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `ESCALATION_EMAIL`.
4. **Import** `flows/customer_support_multi_agent_flow.json`, then re-select the variables in the secret fields the export clears: *Database URL* (Guarded SQL Query) and *Gmail User / App Password / Escalation Email* (Gmail Send Email).
5. **API key** - Settings -> Langflow API Keys (starts with `sk-`, shown once).

## Run via HTTP POST

```powershell
$sec = Read-Host "Langflow API key" -AsSecureString     # not saved in command history
$env:LANGFLOW_API_KEY = [System.Net.NetworkCredential]::new("", $sec).Password
$body = @{ input_value = "What's the status of John Smith's request?"; input_type = "chat"; output_type = "chat"; session_id = "api-demo-1" } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -Uri "http://localhost:7860/api/v1/run/<FLOW_ID>" -Headers @{ "x-api-key" = $env:LANGFLOW_API_KEY } -ContentType "application/json" -Body $body
$r.outputs[0].outputs[0].results.message.text
```
Requests with the same `session_id` share memory ("Please escalate it." escalates John Smith's ticket). Without a key the API returns 403.

## Known limitations

- If the LLM provider fails (invalid key, quota, outage) no agent can run, so prompts cannot handle it; production would add a fallback model, 429 retries with backoff and alerting.
- Responses slow down near the free-tier rate limit; wording varies slightly between runs (hard guarantees are enforced in code, not prompts).
- The Orchestrator's last LLM call only relays the Response reply (`return_direct` could save it); trace token totals double-count nested agents.
- Tickets cannot be created or updated - the SQL tool is read-only by design.
