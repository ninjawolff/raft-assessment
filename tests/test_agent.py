import unittest
from decimal import Decimal

from unittest.mock import patch

from agent import AgentError, analyze, analyze_result, fetch_orders, inspect_raw_orders, parse_order, validate_plan


def plan(**changes):
    result = dict(operation="list", state=None, city=None, buyer=None,
                  total_gt=None, total_lt=None, item=None, category=None, reason=None)
    result.update(changes)
    return result


class OrderAgentTests(unittest.TestCase):
    def setUp(self):
        # Exactly $500 catches an accidental >= in the "over 500" filter.
        self.orders = [
            parse_order("Order 100: Items=monitor, notebook; Total=$500.00; Location=Columbus, OH; Buyer=Sarah Davis"),
            parse_order("Order 101: Buyer=Mike Liu, Location=Cleveland, OH, Total=$1,200.50, Items=mouse, webcam"),
            parse_order("Order 102: Buyer=Rachel Turner; Location=Austin, TX; Total=$700.00; Items=desk"),
        ]

    def test_ohio_over_500_is_strict_and_handles_commas(self):
        result = analyze(self.orders, plan(state="OH", total_gt=500))
        self.assertIn("#101", result)
        self.assertNotIn("#100", result)
        self.assertNotIn("#102", result)
        self.assertEqual(self.orders[1].total, Decimal("1200.50"))

    def test_peripheral_volume_does_not_invent_item_revenue(self):
        result = analyze(self.orders, plan(operation="summary", category="computer_peripherals"))
        self.assertIn("2 matching orders; 3 matching item entries", result)
        self.assertIn("$1,700.50", result)
        self.assertIn("cannot be calculated", result)

    def test_evidence_uses_the_same_filtered_orders_as_the_total(self):
        result = analyze_result(self.orders, plan(operation="summary", state="OH", total_gt=500))
        self.assertEqual([row["order_id"] for row in result["evidence"]["orders"]], ["101"])
        self.assertEqual(result["evidence"]["total_order_value"], "1200.50")
        self.assertEqual(result["evidence"]["scanned_count"], 3)
        self.assertEqual(result["evidence"]["matched_count"], 1)

    def test_quality_reports_every_problem_and_blocks_answers(self):
        raw = ["Order 100: Buyer=Sarah; Location=Columbus, OH; Total=$25; Items=mouse",
               "Order 100: Buyer=Mike; Location=Denver, CO; Total=$30; Items=desk",
               "Order 102: Buyer=Alex; Location=Austin, TX; Total=bad; Items=monitor"]
        orders, report = inspect_raw_orders(raw)
        self.assertEqual(len(orders), 1)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["malformed_records"], 1)
        self.assertEqual(report["duplicate_ids"], 1)
        self.assertEqual([item["row"] for item in report["errors"]], [2, 3])
        with patch("agent.fetch_raw_orders", return_value=raw):
            with self.assertRaises(AgentError):
                fetch_orders()

    def test_unknown_fields_and_bad_numbers_are_rejected(self):
        with self.assertRaises(AgentError):
            validate_plan(plan(command="delete files"))
        with self.assertRaises(AgentError):
            validate_plan(plan(total_gt=True))
        with self.assertRaises(AgentError):
            validate_plan(plan(total_gt=float("nan")))
        with self.assertRaises(AgentError):
            validate_plan(plan(item="monitor", category="computer_peripherals"))

    def test_malformed_order_aborts_instead_of_guessing(self):
        with self.assertRaises(AgentError):
            parse_order("Order 103: Buyer=Alex; Location=Columbus, OH; Total=unknown; Items=mouse")

    def test_structured_order_is_accepted(self):
        parsed = parse_order({"id": 104, "buyer": "Alex", "location": "Miami, FL", "total": 32.50, "items": ["keyboard"]})
        self.assertEqual(parsed.items, ("keyboard",))

    def test_demo_api_returns_parsable_unstructured_orders(self):
        from dummy_customer_api import app
        with app.test_client() as client:
            response = client.get("/api/orders")
            self.assertEqual(response.status_code, 200)
            raw = response.get_json()["raw_orders"]
            self.assertEqual(len(raw), 100)
            parsed = [parse_order(order) for order in raw]
            self.assertEqual(len({order.order_id for order in parsed}), 100)


if __name__ == "__main__":
    unittest.main()
