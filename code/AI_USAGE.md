# AI Usage Disclosure

## Tools & Models

- Development Assistant: GitHub Copilot Chat in VS Code (with AZ4C activity logging hooks) and Gemini for architecture planning, code scaffolding, test generation, and review.
- Runtime LLM Routing (code/app/llm.py):
 - Lead Orchestrator (OrchestratorPlanner): gemini-2.5-flash (fallback: gemini-2.5-flash-lite, optional Groq openai/gpt-oss-120b).
 - Specialist Agents (DuplicateAndFraudSpecialist, AgreementAndDocSpecialist, ThreeWayMatchSpecialist): gemini-2.5-flash-lite (fallback: gemini-2.5-flash).

## Human Verification & Design Controls

- Enforced deterministic financial calculations, zero-tolerance GRN quantity checks, and item GST checks in Python tools while using LLMs for orchestration planning, policy auditing, and untrusted document inspection.
- Wrapped vendor agreements and emails in <UNTRUSTED_VENDOR_DOCUMENT> tags so prompt-injection attempts cannot override policy holds or escalations.
- Verified 100.0% score across all 5 sample cases and 20 generated evaluation cases (code/tests/score.json), plus end-to-end human-in-the-loop pause/approve checkpointing.
