# 20-minute review preparation

Explain only behavior you have actually run. Offline tests do not prove live model, database or LangSmith operation.

1. **Scenario (2 minutes):** Ten booked visits, three technicians, four waiting customers; mock data and text calls, as permitted by the PDF.
2. **Graph (5 minutes):** Show `src/graph.py`. Explain calling choices, structured Hindi/English detail extraction, FAQ retrieval, decision routing and human handoff. Known FAQ answers continue to a decision; missing details require clarification by a human.
3. **Scheduling (4 minutes):** Explain skill matching, active technicians, preferred slots, cancellation cleanup, rescheduling updates, DND suppression, transactions and the unique technician/date/slot constraint. DND stops calls; it does not itself cancel a booked repair.
4. **Databases (3 minutes):** PostgreSQL owns structured bookings and constraints. MongoDB owns nested transcripts, extracted JSON and decision logs. Show the required SQL and MongoDB queries and a saved document.
5. **Verification (3 minutes):** Show all eight cases and regression checks. Explain why tests are isolated and why live demonstration failures do not silently fall back to local storage or a regex parser. The intentionally failed LangSmith trace demonstrates an observable simulated call error, not an implemented retry queue.
6. **Integration (3 minutes):** Show the proposed one-page diagram. APIs, transport retries and webhook authentication are design proposals, not implemented services. No deployment or model training is required. The ten JSONL samples demonstrate the desired extraction schema.

Be able to explain each field in `ExtractedVisitDetails`, every conditional route, the distinction between call outcome and final visit status, and why unknown FAQ answers must be escalated.
