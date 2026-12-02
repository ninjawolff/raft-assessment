"""Run the saved challenge questions against the same five fixed orders."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

from agent import AgentError, analyze_result, parse_order, plan_question
from category_store import CategoryError, load_categories


CHECKS_FILE = Path(__file__).with_name("saved_checks.json")


def list_saved_checks() -> list[dict]:
    return [{"name": check["name"], "question": check["question"]}
            for check in json.loads(CHECKS_FILE.read_text(encoding="utf-8"))["checks"]]


def run_saved_checks(*, live: bool, key: str = "") -> dict:
    if live and not key:
        raise AgentError("Set OPENROUTER_API_KEY before running live saved checks")
    try:
        fixture = json.loads(CHECKS_FILE.read_text(encoding="utf-8"))
        # User edits should not change the expected answers in this fixed fixture.
        categories = load_categories(defaults=True)
        orders = [parse_order(raw) for raw in fixture["orders"]]
    except (OSError, ValueError, KeyError, CategoryError) as exc:
        raise AgentError(f"Could not load saved checks: {exc}") from exc
    results = []
    for check in fixture["checks"]:
        try:
            plan = plan_question(check["question"], key, categories) if live else check["plan"]
            response = analyze_result(orders, plan, categories)
            evidence = response["evidence"]
            actual_ids = [row["order_id"] for row in evidence["orders"]]
            # Use the fixed expected values, not the answer string, as the oracle.
            actual_total = sum((Decimal(row["total"]) for row in evidence["orders"]), Decimal("0"))
            checks = {
                "order IDs": actual_ids == check["expected_order_ids"],
                "whole-order total": actual_total == Decimal(check["expected_whole_order_total"]),
            }
            if live:
                checks = {"query plan": plan == check["plan"], **checks}
            if "expected_item_entries" in check:
                checks["matching item entries"] = evidence.get("matching_item_entries") == check["expected_item_entries"]
            results.append({"name": check["name"], "question": check["question"],
                            "passed": all(checks.values()), "checks": checks,
                            "actual_order_ids": actual_ids, "actual_whole_order_total": f"{actual_total:.2f}",
                            "expected_order_ids": check["expected_order_ids"],
                            "expected_whole_order_total": check["expected_whole_order_total"]})
        except (AgentError, KeyError, ValueError) as exc:
            results.append({"name": check["name"], "question": check["question"],
                            "passed": False, "error": str(exc)})
    return {"mode": "live model and calculation" if live else "offline calculation only",
            "passed": sum(bool(item["passed"]) for item in results),
            "total": len(results), "results": results}
