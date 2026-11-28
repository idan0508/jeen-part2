# Agent-as-tool descriptions (Langflow: Tool Mode -> "Edit Tool Actions" -> Description)

The Orchestrator reads these descriptions to decide which agent to call, so they are part of the prompt design.

## Analysis Agent (tool description)
```
Analysis Agent. Looks up support tickets in the database (read-only SQL), classifies the request, sets urgency and recommends actions. Input: one string "USER_REQUEST: <self-contained request>". Returns a JSON report. Use it for ANY request about a specific customer or ticket, lists or counts of tickets, escalations, or emails to a customer identified by name. Do NOT use it for greetings, general questions or unclear requests.
```

## Response Agent (tool description)
```
Response Agent. Writes the final reply to the user and executes email actions (customer email, escalation to the support team) through Gmail, reporting the real result of each. Input: one string with two labeled lines "USER_REQUEST: <self-contained request>" and "ANALYSIS_REPORT: <Analysis JSON copied unchanged, or none>". Returns the final reply text - return it to the user verbatim.
```
