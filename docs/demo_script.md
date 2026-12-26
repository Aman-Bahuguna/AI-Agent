# 3-Minute Demo Video Script

Before recording: configure keys, start Docker, run `python -m src.seed`, and generate the two shared traces. Confirm live database/model operation.

Record your screen with audio (OBS, Loom, or Windows Game Bar `Win+G`). Keep it crisp and paced:

- **0:00 – 0:25 | Intro & Architecture**
  - Briefly state the problem: 10 appliance repair visits tomorrow, 3 technicians, 4 waiting-list customers.
  - Show [docs/flow_diagram.md](flow_diagram.md) for 10 seconds (Calling → Detail → RAG → Decision → Human Handoff → Dual DB).

- **0:25 – 1:10 | Live Interactive Call (Hindi or English)**
  - Run: `python -m src.cli_demo`
  - Show pressing `1` and entering a Hindi/Hinglish message like:
    `एसी ठंडा नहीं कर रहा है, शिव मंदिर के पीछे, सुबह 11 से 1 बजे आना।`
  - Point out the clean extracted JSON and assigned technician.

- **1:10 – 1:55 | All 8 Edge Cases**
  - Run: `python -m src.run_test_cases`
  - Highlight Case 3 (contradiction → waitlist backfill), Case 6 (burning smell → URGENT safety alert), Case 7 (RAG refuses unknown repair cost → human), Case 8 (DND opt-out), and the `UNIQUE` double-booking check passing.

- **1:55 – 2:30 | Batch Run + PostgreSQL & MongoDB Demo Queries**
  - Run: `python -m src.seed`, then `python -m src.run_batch`
  - Show the **PostgreSQL schedule query** output grouped by technician and the **MongoDB query** finding human handoff cases.
  - Show `sql/schema.sql` and briefly show one saved MongoDB document from `outputs/batch_run_summary.json`.

- **2:30 – 3:00 | LangSmith Traces & Integration Design**
  - Show your two LangSmith traces (`shramii_successful_trace` and `shramii_failed_trace` with the 503 timeout).
  - Briefly flash [docs/integration_design.md](integration_design.md) and close cleanly.
