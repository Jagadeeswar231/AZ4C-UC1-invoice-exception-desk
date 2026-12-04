import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = CODE_DIR.parent
STATE_DIR = CODE_DIR / "state" / "runs"
MOCK_SYSTEM_DIR = REPO_DIR / "mock_system"


def save_run_checkpoint(run_id: str, payload: dict[str, Any]) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR / f"{run_id}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_run_checkpoint(run_id: str) -> dict[str, Any]:
    path = STATE_DIR / f"{run_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"No saved run found for run_id={run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def commit_to_mock_system(result: dict[str, Any], invoice_id: str, vendor_email_body: str | None) -> None:
    """Write finalized/approved decision to mock_system/erp_payment_status.jsonl and outbox."""
    MOCK_SYSTEM_DIR.mkdir(parents=True, exist_ok=True)
    erp_file = MOCK_SYSTEM_DIR / "erp_payment_status.jsonl"

    record = {
        "invoice_id": invoice_id,
        "case_id": result["case_id"],
        "status": result["decision"],
        "reason_code": result["reason_code"],
        "amount": result["amount"],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    with erp_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    if result["decision"] == "hold" and vendor_email_body:
        outbox_dir = MOCK_SYSTEM_DIR / "outbox"
        outbox_dir.mkdir(parents=True, exist_ok=True)
        (outbox_dir / f"{invoice_id}.md").write_text(vendor_email_body, encoding="utf-8")

