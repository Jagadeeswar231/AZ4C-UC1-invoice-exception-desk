# System Architecture - AP Invoice Exception Desk

## Overview

The system uses an Orchestrator + Parallel Specialists pattern backed by deterministic SQLite/CSV tools and file-backed human-in-the-loop checkpoints:

1. CLI (code/app/__main__.py): Entry point for run, approve, and eval commands plus rubric scoring.
2. Lead Orchestrator (code/app/orchestrator.py): Dynamically selects specialists, runs DuplicateAndFraudSpecialist and AgreementAndDocSpecialist in parallel, short-circuits 3-way matching on DUPLICATE or VENDOR_BLOCKED, and runs a bounded retry loop on ThreeWayMatchSpecialist.
3. Specialists (code/app/specialists.py):
 - DuplicateAndFraudSpecialist: Checks duplicate invoices/payments, blocked vendors, and recent bank account changes (> INR 5,00,000 within 30 days).
 - AgreementAndDocSpecialist: Extracts signed item price revisions and isolates untrusted vendor emails.
 - ThreeWayMatchSpecialist: Verifies PO vs GRN quantities (0% tolerance), unit prices (+/-2% band against active signed agreement or PO), and line/header GST.
 - Policy & Comms Specialist: Applies priority ordering (DUPLICATE > VENDOR_BLOCKED > BANK_CHANGE_RISK > UNKNOWN_PO > MISSING_GRN > QTY_SHORT > PRICE_VARIANCE > GST_MISMATCH), approval thresholds, and drafts vendor hold emails.
4. State & Mock ERP (code/app/state.py): Persists paused runs to code/state/runs/<run_id>.json and writes approved outcomes to ../mock_system/.
