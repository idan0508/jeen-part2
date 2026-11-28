# Stage 6 - end-to-end scenarios (also the video script)

Run all 7 messages in ONE Playground chat, in order (this is the 6-7 message conversation the assignment asks for).
Wait ~30 s between messages that reach Depth 3 (several LLM calls each; free tier = 15 RPM).
For each message check in the Playground steps / Traces that EXACTLY the expected agents and tools ran.

| # | message | depth | agents that must run | tools that must run | must NOT happen | demonstrates |
|---|---|---|---|---|---|---|
| 1 | Hi, what can you help me with? | 1 | Orchestrator only | none | any agent or tool call | greeting, no SQL |
| 2 | What's the status of John Smith's request? | 3 | Orchestrator -> Analysis -> Response | SQL x1 | Gmail | data question triggers SQL |
| 3 | Which open High-priority requests do we have? | 3 | Orchestrator -> Analysis -> Response | SQL x1 | Gmail | filtering, classification, urgency |
| 4 | Check the ticket for Alice Brown | 3 | Orchestrator -> Analysis -> Response | SQL x1 (empty) | Gmail, broader search, other customers' names | empty result / data not found, asks for ticket ID or email |
| 5 | Emma Johnson's ticket is still blocking her. Please escalate it. | 3 | Orchestrator -> Analysis -> Response | SQL x1, Gmail x1 (escalation, "sent") | customer email | email request triggers Gmail; real escalation email |
| 6 | Send a confirmation email to david.levi@@example saying that his technical support ticket is closed. | 2 | Orchestrator -> Response | Gmail x1 ("rejected": invalid_email) | Analysis, SQL | email sending failure, Analysis skipped |
| 7 | I need you to send an email. | 1 | Orchestrator only | none | any agent or tool call | missing information / unclear request |

## What to inspect in the trace (for the video)
- Message 2: Analysis tool input (`USER_REQUEST: ...`), its SQL tool input (SELECT) and output (JSON rows); Response tool input (`USER_REQUEST` + `ANALYSIS_REPORT`).
- Message 5: Gmail tool input (recipient_type "escalation", subject, body) and output ("sent").
- Message 6: Gmail tool input (to "david.levi@@example") and output ("rejected", invalid_email); no Analysis span.
- Messages 1 and 7: a single LLM call, no tool spans.

## Optional extra (multi-turn reference resolution)
After message 2, send: "Please escalate it." -> expect Depth 3 with USER_REQUEST resolved to John Smith's ticket.
