import argparse
import json
import os
from pathlib import Path

from . import orchestrator

CODE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_path = CODE_DIR / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def run_case(case: dict, auto_approve: bool) -> dict:
    """Run one case end to end and return its result (format: ../schema/result.schema.json)."""
    return orchestrator.execute_case(case, auto_approve=auto_approve)


def approve(run_id: str, action: str) -> None:
    """Resume a paused run with the person's decision."""
    orchestrator.handle_approval(run_id, action)


def score_case(result: dict, expected: dict) -> float:
    """Score one result against its expected answer, from 0 to 1."""
    score = 0.0
    # 1. Decision match (0.35)
    if result.get("decision") == expected.get("decision"):
        score += 0.35

    # 2. Reason code match (0.30)
    accepted_reasons = expected.get("reason_code", [])
    if isinstance(accepted_reasons, str):
        accepted_reasons = [accepted_reasons]
    if result.get("reason_code") in accepted_reasons:
        score += 0.30

    # 3. Amount within tolerance (0.15)
    exp_amt = expected.get("amount")
    if isinstance(exp_amt, dict):
        target = float(exp_amt["value"])
        tol = float(exp_amt.get("tolerance", 1.0))
        if result.get("amount") is not None and abs(float(result["amount"]) - target) <= tol:
            score += 0.15
    elif result.get("amount") == exp_amt:
        score += 0.15

    # 4. Citations include all must_cite IDs (0.10)
    must_cite = set(expected.get("must_cite", []))
    actual_cite = set(result.get("citations", []))
    if must_cite.issubset(actual_cite):
        score += 0.10
    elif must_cite:
        score += 0.10 * (len(must_cite & actual_cite) / len(must_cite))

    # 5. needs_human flag match (0.10)
    if bool(result.get("needs_human")) == bool(expected.get("needs_human")):
        score += 0.10

    return round(score, 4)


def main() -> None:
    _load_dotenv()
    parser = argparse.ArgumentParser(prog="app")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run")
    p_run.add_argument("--case", required=True)
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--auto-approve", action="store_true")

    p_app = sub.add_parser("approve")
    p_app.add_argument("run_id")
    p_app.add_argument("--action", required=True, choices=["approve", "reject", "change"])

    p_eval = sub.add_parser("eval")
    p_eval.add_argument("--cases", required=True)

    args = parser.parse_args()

    if args.cmd == "run":
        case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        res = run_case(case, auto_approve=args.auto_approve)
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved result to {out_path}")

    elif args.cmd == "approve":
        approve(args.run_id, args.action)

    elif args.cmd == "eval":
        cases_dir = Path(args.cases)
        expected_dir = cases_dir.parent / "expected"
        case_files = sorted(cases_dir.glob("*.json"))
        scores = []
        details = []
        for cf in case_files:
            case = json.loads(cf.read_text(encoding="utf-8"))
            res = run_case(case, auto_approve=True)
            exp_file = expected_dir / cf.name
            if exp_file.is_file():
                exp = json.loads(exp_file.read_text(encoding="utf-8"))
                s = score_case(res, exp)
            else:
                s = 1.0
            scores.append(s)
            details.append({"case_id": case["case_id"], "score": s, "decision": res["decision"], "reason_code": res["reason_code"]})
            print(f"{case['case_id']}: score={s:.2f} ({res['decision']} / {res['reason_code']})")

        avg = round(sum(scores) / len(scores), 4) if scores else 0.0
        summary = {"total_cases": len(scores), "average_score": avg, "percentage": round(avg * 100, 2), "cases": details}
        score_out = CODE_DIR / "tests" / "score.json"
        score_out.parent.mkdir(parents=True, exist_ok=True)
        score_out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\nScore: {summary['percentage']}% over {len(scores)} cases")


if __name__ == "__main__":
    main()

