# Integration design (proposed; no API implementation required)

```mermaid
flowchart LR
    Booking[Booking platform] -->|Tomorrow visits| API[Orchestrator API]
    API -->|Mock call or provider| Calls[Call adapter]
    Calls -->|DTMF / text / status webhook| Graph[LangGraph]
    Graph --> PG[(PostgreSQL)]
    Graph --> Mongo[(MongoDB)]
    Graph --> Smith[LangSmith]
    Graph -->|Schedule / handoff event| Booking
    Booking --> Human[Human coordinator]
```

| Interface | Purpose |
|---|---|
| `POST /campaigns` | Accept tomorrow's visits and start confirmation calls. |
| `GET /schedule?date=...` | Return technician assignments and decision reasons. |
| `POST /calls/events` | Receive authenticated DTMF, transcript and call-status webhooks. |
| `POST /handoffs/{id}/resolve` | Record a human's decision. |
| Outbound `visit.updated`, `handoff.created`, `customer.dnd` | Synchronize the booking platform. |

**Data ownership:** PostgreSQL owns `customers`, `visits`, `technicians`, `waiting_list`, `call_responses`, `final_schedule`. MongoDB `agent_runs` stores transcripts, extracted JSON and decision logs. LangSmith records execution traces. Booking IDs connect all three.

**Failure handling:** Proposed webhooks verify provider signatures and deduplicate event IDs. Retry transient transport failures with a bounded backoff; record exhausted calls for human follow-up. Scheduling transactions and a technician/date/slot unique constraint prevent conflicting writes. Roll back failed assignments. Unknown FAQ answers, incomplete details, model failures and safety hazards create human handoffs; safety hazards have urgent priority. Check DND before outreach.

**Prototype boundary:** Text simulation, database transactions and human-handoff records are implemented. Network APIs, webhook delivery, retry queues and a staffed support inbox are proposed integration components only.
