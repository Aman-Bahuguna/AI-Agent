# Agent Flow Diagram — Shramii Voice AI Agent

This diagram mirrors the exact **LangGraph `StateGraph`** implemented in [src/graph.py](../src/graph.py).

```mermaid
flowchart TD
    START([START]) --> CALL["1. Calling Agent<br/>'Press 1 confirm, 2 cancel, 3 reschedule'"]

    CALL -->|"DTMF 1 or 3"| DETAIL["2. Detail Agent<br/>Hindi / Hinglish / English -> Structured JSON"]
    CALL -->|"DTMF 2, 7 (wrong key),<br/>or NO_ANSWER"| DEC["3. Decision Agent<br/>Assign tech / Free slot / Backfill waitlist"]

    DETAIL -->|"is_dnd = true<br/>('Do not call me again')"| DEC
    DETAIL -->|"is_urgent_safety = true<br/>('burning smell')"| HANDOFF["Human Handoff Node<br/>(URGENT / NORMAL priority)"]
    DETAIL -->|"Contradiction:<br/>Pressed 1 then 'not home'"| DEC
    DETAIL -->|"intent = 'question'"| RAG["RAG Node<br/>Search FAQ & Price List"]
    DETAIL -->|"is_vague_time = true<br/>('after lunch, maybe')"| HANDOFF
    DETAIL -->|"Clear details & slot"| DEC
    DETAIL -->|"Missing details / model error"| HANDOFF
    CALL -->|"Existing DND: skip outreach"| DEC

    RAG -->|"Not in FAQ /<br/>Unknown repair cost"| HANDOFF
    RAG -->|"Answer found"| DEC
    SAVE["Save Records<br/>PostgreSQL + MongoDB"]

    DEC -->|"Requested slot full"| HANDOFF
    DEC -->|"Confirmed / Rescheduled /<br/>Cancelled / DND / Follow-up"| SAVE

    HANDOFF --> SAVE
    SAVE --> END([END])
```

## Routing Summary
- **Deterministic routing** handles business rules (DTMF choices, DND compliance, safety escalation, double-booking check).
- **LLM + Structured Output** (LangChain) extracts clean JSON from free-form Hindi, Hinglish, or English customer text.
- **Grounded RAG** answers only from [data/faq_and_pricing.md](../data/faq_and_pricing.md). If confidence is low or exact repair cost is unlisted, it refuses to guess and hands off to a human.
- **Hard DB guarantee**: `UNIQUE (technician_id, visit_date, time_slot)` in PostgreSQL ensures no double-booking even under concurrent calls.
