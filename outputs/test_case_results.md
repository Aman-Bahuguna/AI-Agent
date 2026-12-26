# Test Case Results (All 8 Required Cases)

- **Mode:** live databases and model
- **Passed:** 8 / 8
- **Double-booking DB constraint (`UNIQUE(technician_id, visit_date, time_slot)`):** PASS (blocked)

| Case | Customer Behaviour | Final Status | Human Handoff | One-Line Decision Reason |
|---:|---|---|---|---|
| 1 | Presses 7 | `wrong_key` | No | Invalid DTMF key '7'; recorded for follow-up. |
| 2 | Does not answer | `no_answer` | No | No answer on confirmation call; recorded for follow-up. |
| 3 | Presses 1, then says "Actually, I will not be home" | `cancelled` | No | Customer pressed 1 then said they won't be home; visit cancelled and slot freed for waitlist. |
| 4 | Says "Come sometime after lunch, maybe" | `needs_human` | Yes (NORMAL) | Sent to human (NORMAL): Customer provided a vague/unclear time slot. |
| 5 | Asks for a slot that is already full | `needs_human` | Yes (NORMAL) | Sent to human (NORMAL): Requested slot 09:00-11:00 is fully booked (alternatives: 11:00-13:00, 14:00-16:00, 16:00-18:00). |
| 6 | Reports a burning smell from the appliance | `urgent_human` | Yes (URGENT) | Sent to human (URGENT): Safety hazard reported (burning smell/smoke/spark). |
| 7 | Asks "How much will the repair cost?", which the agent does not know | `needs_human` | Yes (NORMAL) | Sent to human (NORMAL): Customer question not found in FAQ/price list. |
| 8 | Says "Do not call me again" | `dnd` | No | Customer requested Do Not Call; opted out immediately and stopped outreach. |
