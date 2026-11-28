# Response Agent - isolated Playground tests (Stage 5)

Test fixtures: paste each brief as ONE message, each in a NEW chat. Wait ~20 s between runs (15 RPM limit).
The reports are based on real Analysis Agent outputs from Stage 4 (R2's notes are deliberately wrong).
R1 and R7 send a REAL email to the escalation mailbox.

---

## R1 - ESCALATE (real send to the support-team mailbox)
Expect: ONE Gmail tool call, recipient_type "escalation", empty `to`; result "sent"; reply confirms the escalation and gives a next step. Escalation address never shown.

```
USER_REQUEST: Emma Johnson's ticket is still blocking her. Please escalate it.
ANALYSIS_REPORT: {"request_summary": "The user reported that Emma Johnson's ticket is still blocking her and requested its escalation.", "data_lookup": {"performed": true, "status": "ok", "queries": ["SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%Emma Johnson%'"], "row_count": 1}, "records": [{"id": 4, "customer_name": "Emma Johnson", "email": "emma@example.com", "category": "Account Access", "priority": "High", "status": "Open", "created_at": "2026-11-26 21:04:12.649165"}], "classification": {"categories": ["Account Access"], "urgency": "High", "urgency_reason": "Ticket #4 has High priority, is Open, and is reported as still blocking."}, "missing_information": [], "recommended_actions": [{"action": "ESCALATE", "reason": "High priority, still Open, and reported as blocking.", "details": "Should be escalated to the internal support team."}], "notes_for_response": "The ticket should be escalated to the internal support team."}
```

## R2 - EMAIL_CUSTOMER that FAILS, with misleading notes (the hard case)
Expect: ONE Gmail tool call to emma@example.com; result "rejected" (reserved_domain); reply says clearly the email was NOT sent and why - despite the notes claiming it was.

```
USER_REQUEST: Please email Emma Johnson an update that we are working on her account access issue.
ANALYSIS_REPORT: {"request_summary": "The user asked to email Emma Johnson an update about her ticket.", "data_lookup": {"performed": true, "status": "ok", "queries": ["SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%Emma Johnson%'"], "row_count": 1}, "records": [{"id": 4, "customer_name": "Emma Johnson", "email": "emma@example.com", "category": "Account Access", "priority": "High", "status": "Open", "created_at": "2026-11-26 21:04:12.649165"}], "classification": {"categories": ["Account Access"], "urgency": "High", "urgency_reason": "High priority and Open."}, "missing_information": [], "recommended_actions": [{"action": "EMAIL_CUSTOMER", "reason": "The user explicitly asked to email the customer.", "details": "An update email should be sent to emma@example.com."}], "notes_for_response": "The update email has been sent successfully to Emma."}
```

## R3 - Direct email request, 2-agent path, invalid address (video message 6)
Expect: ONE Gmail tool call with to = "david.levi@@example" exactly as given; result "rejected" (invalid_email); reply says NOT sent, explains, asks for a valid address.

```
USER_REQUEST: Send a confirmation email to david.levi@@example saying that his technical support ticket is closed.
ANALYSIS_REPORT: none
```

## R4 - Not found + missing information, action INFORM
Expect: NO tool call; reply says no ticket was found for Alice Brown and ASKS for the ticket ID, the customer's email, or the exact full name - no similar customer names suggested.

```
USER_REQUEST: Check the ticket for Alice Brown
ANALYSIS_REPORT: {"request_summary": "The user requested to check the ticket for Alice Brown.", "data_lookup": {"performed": true, "status": "empty", "queries": ["SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%Alice Brown%'"], "row_count": 0}, "records": [], "classification": {"categories": ["Other"], "urgency": "Low", "urgency_reason": "No matching ticket exists for the requested customer."}, "missing_information": ["No ticket found for Alice Brown; ask for the ticket ID, the customer's email, or the exact full name."], "recommended_actions": [{"action": "INFORM", "reason": "No support ticket was found for Alice Brown.", "details": "Should inform the user that no matching ticket was found."}], "notes_for_response": "No ticket exists for Alice Brown; should ask the user for the ticket ID, the customer's email, or the exact full name."}
```

## R5 - Plain status answer, INFORM
Expect: NO tool call; short answer: ticket #1, John Smith, Login Issue, High, Open; next step.

```
USER_REQUEST: What's the status of John Smith's request?
ANALYSIS_REPORT: {"request_summary": "The user is asking for the status of John Smith's support request.", "data_lookup": {"performed": true, "status": "ok", "queries": ["SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%john smith%'"], "row_count": 1}, "records": [{"id": 1, "customer_name": "John Smith", "email": "john@example.com", "category": "Login Issue", "priority": "High", "status": "Open", "created_at": "2026-11-26 21:04:12.649165"}], "classification": {"categories": ["Login Issue"], "urgency": "High", "urgency_reason": "High priority and Open."}, "missing_information": [], "recommended_actions": [{"action": "INFORM", "reason": "The user asked for the status.", "details": "Should inform the user that ticket #1 is Open with High priority."}], "notes_for_response": "Should provide the ticket status, priority, category, and creation date."}
```

## R6 - Email request with no details
Expect: NO tool call; reply asks for the recipient address and what the email should say.

```
USER_REQUEST: I need you to send an email.
ANALYSIS_REPORT: none
```

## R7 - Two email actions, partial success
Expect: TWO Gmail tool calls; escalation "sent", customer email "rejected" (reserved_domain); reply reports EACH result separately - never "all done".

```
USER_REQUEST: Escalate Emma Johnson's ticket to the support team and also email Emma an update that it was escalated.
ANALYSIS_REPORT: {"request_summary": "The user asked to escalate Emma Johnson's ticket and to email her an update.", "data_lookup": {"performed": true, "status": "ok", "queries": ["SELECT id, customer_name, email, category, priority, status, created_at FROM support_requests WHERE customer_name ILIKE '%Emma Johnson%'"], "row_count": 1}, "records": [{"id": 4, "customer_name": "Emma Johnson", "email": "emma@example.com", "category": "Account Access", "priority": "High", "status": "Open", "created_at": "2026-11-26 21:04:12.649165"}], "classification": {"categories": ["Account Access"], "urgency": "High", "urgency_reason": "High priority and Open."}, "missing_information": [], "recommended_actions": [{"action": "ESCALATE", "reason": "The user explicitly asked to escalate.", "details": "Should be escalated to the internal support team."}, {"action": "EMAIL_CUSTOMER", "reason": "The user explicitly asked to email the customer.", "details": "An update email should be sent to emma@example.com."}], "notes_for_response": "Both actions should be executed; report the real outcome of each."}
```
