# Shramii Voice AI Agent

Assignment-scoped text simulation: 10 visits tomorrow, 3 technicians and 4 waiting-list customers. No deployment, real phone calls or model training is required. All customer records and FAQ prices are mock data.

## Setup and live demo

Use Python 3.12 and Docker Desktop with its Linux engine running. The assignment containers bind only to localhost: PostgreSQL on port 55432 and MongoDB on 57017, avoiding conflicts with existing database services.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env locally: one supported model API key plus LANGSMITH_API_KEY.
docker compose up -d
python -m src.seed
python -m src.cli_demo
python -m src.run_test_cases
# Tests reset the configured mock databases; reseed for the batch demonstration.
python -m src.seed
python -m src.run_batch
python -m src.run_langsmith_demo
```

Do not overwrite an existing `.env`. Never commit API keys. `src.seed` and the live eight-case runner reset the configured databases: use only dedicated assignment databases. The CLI, batch and trace runners preserve existing records. Run seed again when the date changes. PostgreSQL and MongoDB connection failures stop the demo instead of silently substituting local files. A model failure routes the customer to human review instead of silently using regex extraction.

The trace runner publishes only mock inputs, verifies remote success/failure status, and saves two share links in `outputs/langsmith_traces_summary.json`. Configure a supported provider/model available to your account; no model API calls have been verified until you supply a working key.

## Offline verification

```powershell
python -B -m unittest discover -s tests -v
$env:SHRAMII_OFFLINE_TESTS='1'
$env:LANGSMITH_TRACING='false'
python -B -m src.run_test_cases
Remove-Item Env:SHRAMII_OFFLINE_TESTS
Remove-Item Env:LANGSMITH_TRACING
```

These checks use in-memory SQLite/document storage and deterministic extraction. Results are labelled **offline regression**, not evidence of live PostgreSQL, MongoDB, model calls or LangSmith. Run the live commands before submission to replace them with live evidence. Failed case assertions exit unsuccessfully.

To verify the same regression cases against real PostgreSQL and MongoDB while model keys are unavailable:

```powershell
$env:SHRAMII_TEST_DATABASES='live'
python -B -m unittest discover -s tests -v
Remove-Item Env:SHRAMII_TEST_DATABASES
```

This opt-in mode resets the configured assignment databases for each case. It still uses deterministic model responses; it does not verify the LLM API or LangSmith credentials.

## Required flow and data

- LangGraph connects calling, detail, RAG, decision and human-handoff nodes with conditional routing.
- LangChain prompts and structured model output extract Hindi/English details. Missing details and model failures require a human.
- RAG retrieves from [the mock FAQ and price list](data/faq_and_pricing.md), then uses a model to verify that the excerpt answers the question. Unknown answers go to a human. Known answers continue to a scheduling decision.
- Cancellation releases an existing assignment; rescheduling updates it; repeated confirmation preserves one booking. DND blocks later outreach without treating an opt-out as cancellation. Waiting-list customers retain their requested slots, and only qualified active technicians are assigned.
- Scheduling decisions use transactions and `UNIQUE(technician_id, visit_date, time_slot)` to prevent double-booking. Failed writes roll back and request human review.

| Database | Stored data | Why |
|---|---|---|
| PostgreSQL | Customers, visits, technicians, waiting list, call responses, final schedule | Structured relations, foreign keys, transactions and uniqueness constraints protect booking consistency. |
| MongoDB | Transcripts, extracted JSON, agent decisions and RAG evidence in `agent_runs` | Nested AI records and variable-length transcripts fit flexible documents. |

Show [the PostgreSQL schema](sql/schema.sql) and execute [tomorrow's schedule query](sql/tomorrow_schedule.sql). The batch runner executes the same schedule projection and prints human handoffs. Show a saved MongoDB document and this query:

```javascript
db.agent_runs.find({handoff_required: true})
```

## Submission checklist

- [x] Local source, setup instructions, [flow diagram](docs/flow_diagram.md) and [integration design](docs/integration_design.md).
- [x] [10 schema-valid training examples](data/finetune_samples.jsonl); no training required.
- [x] [Eight-case offline results](outputs/test_case_results.md) and regression checks.
- [x] Real PostgreSQL/MongoDB verified: 18 regression checks, all eight assignment cases, and the ten-visit batch pass with simulated model responses.
- [ ] Replace rejected API keys, verify real LangChain calls, and regenerate results with the live model.
- [ ] Configure LangSmith and generate two verified shared trace links.
- [ ] Record the 3-minute video using [the script](docs/demo_script.md).
- [ ] Publish the repository and submit its URL, video, trace links and your full name by email.

The integration page describes future platform integration; it is not an implemented API service. No deployment is needed. Be ready to explain all code in the company's 20-minute review.
