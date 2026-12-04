import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from . import llm, specialists, state, tools

VALID_SPECIALISTS = {
    "DuplicateAndFraudSpecialist",
    "AgreementAndDocSpecialist",
    "ThreeWayMatchSpecialist",
}


def _plan_specialists(trace_id: str, invoice: dict[str, Any], vendor: dict[str, Any] | None) -> list[str]:
    """Orchestrator dynamically selects which specialist agents to run based on case context."""
    default_plan = [
        "DuplicateAndFraudSpecialist",
        "AgreementAndDocSpecialist",
        "ThreeWayMatchSpecialist",
    ]
    if vendor and str(vendor.get("status", "")).lower() == "blocked":
        heuristic_plan = ["DuplicateAndFraudSpecialist"]
    elif not invoice.get("po_id"):
        heuristic_plan = ["DuplicateAndFraudSpecialist"]
    else:
        heuristic_plan = default_plan

    try:
        plan_resp = llm.invoke_json_agent(
            trace_id=trace_id,
            agent_name="OrchestratorPlanner",
            preferred_provider="gemini",
            system_prompt=(
                "You are the Lead AP Orchestrator Agent. Choose the minimal subset of specialist agents needed "
                "from ['DuplicateAndFraudSpecialist', 'AgreementAndDocSpecialist', 'ThreeWayMatchSpecialist']. "
                "Rules: Always include DuplicateAndFraudSpecialist first because DUPLICATE and VENDOR_BLOCKED have highest priority. "
                "Skip ThreeWayMatchSpecialist if vendor is already blocked or PO is missing. "
                "Return JSON: {\"selected_specialists\": [...], \"plan_rationale\": \"...\"}."
            ),
            user_prompt=json.dumps(
                {
                    "invoice": invoice,
                    "vendor_status": vendor.get("status") if vendor else "unknown",
                    "recommended_plan": heuristic_plan,
                },
                default=str,
            ),
        )
        chosen = [s for s in plan_resp.get("selected_specialists", []) if s in VALID_SPECIALISTS]
        if "DuplicateAndFraudSpecialist" not in chosen:
            chosen.insert(0, "DuplicateAndFraudSpecialist")
        return list(dict.fromkeys(chosen))
    except Exception:
        return heuristic_plan


def execute_case(case: dict[str, Any], auto_approve: bool = False) -> dict[str, Any]:
    case_id = case["case_id"]
    invoice_id = case["input"]["invoice_id"]
    trace_id = f"trace-{case_id}-{uuid.uuid4().hex[:8]}"

    invoice = tools.get_invoice_header(invoice_id)
    if not invoice:
        raise ValueError(f"Invoice {invoice_id} not found in DATA_DIR")

    vendor = tools.get_vendor(invoice["vendor_id"])
    selected_plan = _plan_specialists(trace_id, invoice, vendor)

    # Phase 1: Run DuplicateAndFraudSpecialist and AgreementAndDocSpecialist in parallel
    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_fraud = pool.submit(specialists.run_duplicate_and_fraud_specialist, trace_id, invoice)
        fut_agr = (
            pool.submit(specialists.run_agreement_and_doc_specialist, trace_id, invoice)
            if "AgreementAndDocSpecialist" in selected_plan
            else None
        )
        fraud_res = fut_fraud.result()
        agr_res = fut_agr.result() if fut_agr else {"agreement_id": None, "revisions": {}}

    # Dynamic short-circuit: if DUPLICATE or VENDOR_BLOCKED is already confirmed, skip 3-way match
    high_priority_escalations = {"DUPLICATE", "VENDOR_BLOCKED"} & set(fraud_res["reasons"])
    if high_priority_escalations or "ThreeWayMatchSpecialist" not in selected_plan:
        match_res = {"reasons": [], "citations": [], "line_diagnostics": []}
    else:
        # Bounded retry loop (max 2 retries) if ThreeWayMatchSpecialist raises an anomaly or disagreement
        match_res = {"reasons": [], "citations": [], "line_diagnostics": []}
        feedback = ""
        for attempt in range(3):
            match_res = specialists.run_three_way_match_specialist(
                trace_id=trace_id,
                invoice=invoice,
                agreement_context=agr_res,
                retry_feedback=feedback,
            )
            if (
                attempt < 2
                and agr_res.get("agreement_id")
                and "PRICE_VARIANCE" in match_res["reasons"]
            ):
                feedback = (
                    f"Verify whether signed agreement {agr_res['agreement_id']} applies to this invoice date."
                )
                continue
            break

    combined_reasons = fraud_res["reasons"] + match_res["reasons"]
    combined_citations = fraud_res["citations"] + match_res["citations"]

    final_pkg = specialists.run_policy_and_comms_specialist(
        trace_id=trace_id,
        invoice=invoice,
        all_reasons=combined_reasons,
        all_citations=combined_citations,
        line_diagnostics=match_res.get("line_diagnostics", []),
    )

    result: dict[str, Any] = {
        "case_id": case_id,
        "decision": final_pkg["decision"],
        "reason_code": final_pkg["reason_code"],
        "amount": final_pkg["amount"],
        "citations": final_pkg["citations"],
        "needs_human": final_pkg["needs_human"],
        "trace_id": trace_id,
        "other_reasons": final_pkg["other_reasons"],
        "orchestrator_plan": selected_plan,
        "lines": match_res.get("line_diagnostics", []),
    }

    # Human-in-the-loop gate (Part B)
    if result["needs_human"] and not auto_approve:
        state.save_run_checkpoint(
            trace_id,
            {
                "run_id": trace_id,
                "status": "pending_approval",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "invoice_id": invoice_id,
                "result": result,
                "vendor_email_body": final_pkg["vendor_email_body"],
            },
        )
        print(f"[PAUSED FOR APPROVAL] run_id={trace_id} | decision={result['decision']} | reason={result['reason_code']}")
        print(f"Resume with: python -m app approve {trace_id} --action approve|reject|change")
        return result

    state.commit_to_mock_system(result, invoice_id, final_pkg["vendor_email_body"])
    return result


def handle_approval(run_id: str, action: str) -> dict[str, Any]:
    checkpoint = state.load_run_checkpoint(run_id)
    if checkpoint.get("status") != "pending_approval":
        raise RuntimeError(f"Run {run_id} is already in status={checkpoint.get('status')}")

    result = checkpoint["result"]
    invoice_id = checkpoint["invoice_id"]

    if action == "reject":
        checkpoint["status"] = "rejected"
        checkpoint["resolved_at"] = datetime.now(timezone.utc).isoformat()
        state.save_run_checkpoint(run_id, checkpoint)
        print(f"[REJECTED] Run {run_id} rejected. Nothing written to mock_system/.")
        return result

    if action == "change":
        result["decision"] = "escalate" if result["decision"] == "hold" else "hold"

    checkpoint["status"] = f"resolved:{action}"
    checkpoint["resolved_at"] = datetime.now(timezone.utc).isoformat()
    checkpoint["result"] = result
    state.save_run_checkpoint(run_id, checkpoint)
    state.commit_to_mock_system(result, invoice_id, checkpoint.get("vendor_email_body"))
    print(f"[APPROVED:{action}] Run {run_id} committed to mock_system/ (decision={result['decision']}).")
    return result

