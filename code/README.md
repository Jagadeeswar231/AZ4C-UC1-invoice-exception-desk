# AP Invoice Exception Desk (AZ4C-UC1)

Multi-agent Accounts Payable (AP) invoice exception resolution desk built for **Kestrel Auto Components Pvt Ltd** (AZ4C-UC1). The system orchestrates specialized AI agents and deterministic ERP/document tools to evaluate incoming supplier invoices against purchase orders, goods receipts (GRNs), item tax rates, vendor master records, and signed vendor price agreements.

## Setup

- Python 3.12+
- Dependencies in code/requirements.txt (google-genai==1.5.0, groq==0.18.0, pydantic==2.10.6)

`powershell
cd code
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
`

Add GEMINI_API_KEY (and optionally GROQ_API_KEY) to code/.env. Never commit code/.env.

## CLI Commands

- Run single case (pauses for human approval if needs_human is true):
 python -m app run --case ../samples/UC1-S02.json --out tests/hitl_demo.json
- Resume paused run:
 python -m app approve <RUN_ID> --action approve
- Run in auto-approve mode:
 python -m app run --case ../samples/UC1-S01.json --out tests/sample_out.json --auto-approve
- Evaluate sample cases or 20-case test suite (writes code/tests/score.json):
 python -m app eval --cases ../samples
 python -m app eval --cases tests/cases
