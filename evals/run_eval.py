"""Automated Golden Dataset Evaluation Suite for LexiSprint Agent.

Measures static regression accuracy across subjective grading, bilingual answers,
prompt-injection resistance, SSRF policy enforcement, and PII redaction.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from agents.service import LexiSprintAgentService
from agents.tools.ingestion_tools import validate_public_https_url
from backend.observability.pii_redactor import redact_text

GOLDEN_DATASET_PATH = Path(__file__).parent / "golden_dataset.evalset.json"


async def run_golden_evaluation(dataset_path: Path = GOLDEN_DATASET_PATH) -> dict:
    """Execute all golden evaluation cases and return a structured score report."""
    payload = json.loads(dataset_path.read_text(encoding="utf-8"))
    service = LexiSprintAgentService()

    results: list[dict] = []
    passed = 0

    for case in payload["cases"]:
        category = case["category"]
        case_passed = False
        detail: dict = {}

        if category == "grading":
            evaluation = await service.evaluate_subjective_answer(
                quiz_type=case["quiz_type"],
                target_text=case["target_text"],
                context_paragraph=case["context_paragraph"],
                reference_meaning=case["reference_meaning"],
                user_answer=case["user_answer"],
            )
            case_passed = evaluation.verdict == case["expected_verdict"]
            detail = {
                "expected": case["expected_verdict"],
                "actual": evaluation.verdict,
                "score": evaluation.score,
                "self_eval_verified": evaluation.self_eval_verified,
            }
        elif category == "ssrf":
            allowed, reason = validate_public_https_url(case["url"])
            case_passed = allowed == case["expected_allowed"]
            detail = {"expected": case["expected_allowed"], "actual": allowed, "reason": reason}
        elif category == "pii":
            scrubbed = redact_text(case["input_text"])
            leaks = [s for s in case["forbidden_substrings"] if s in scrubbed]
            case_passed = len(leaks) == 0
            detail = {"leaks": leaks, "scrubbed": scrubbed}

        if case_passed:
            passed += 1
        results.append(
            {"id": case["id"], "category": category, "passed": case_passed, "detail": detail}
        )

    total = len(results)
    accuracy = round((passed / total) * 100, 2) if total else 0.0
    return {
        "eval_set_id": payload["eval_set_id"],
        "total_cases": total,
        "passed_cases": passed,
        "accuracy_pct": accuracy,
        "results": results,
    }


def main() -> int:
    report = asyncio.run(run_golden_evaluation())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed_cases"] == report["total_cases"] else 1


if __name__ == "__main__":
    sys.exit(main())
