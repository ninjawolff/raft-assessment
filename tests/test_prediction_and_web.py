import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from agent import AgentError, Order
from prediction import forecast_next_order
from web_app import app


def synthetic_orders(count=30):
    return [Order(str(i), None, "Buyer", "Columbus, OH", Decimal(str(25 + 3 * (i - 100))), ("mouse",))
            for i in range(100, 100 + count)]


class PredictiveModelTests(unittest.TestCase):
    def test_linear_trend_and_holdout_no_leakage(self):
        orders = synthetic_orders()
        result = forecast_next_order(orders)
        self.assertEqual(result["next_order_id"], 130)
        self.assertAlmostEqual(result["predicted_total"], 115.0, places=2)
        self.assertEqual(result["training_orders"], 24)
        self.assertEqual(result["holdout_orders"], 6)
        self.assertLess(result["holdout_mae"], 0.01)
        self.assertGreater(result["baseline_mae"], 0)

    def test_model_rejects_insufficient_history(self):
        with self.assertRaises(AgentError):
            forecast_next_order(synthetic_orders(9))


class WebAppTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_page_has_question_and_forecast(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Ask about orders", page.data)
        self.assertIn(b"Next order forecast", page.data)

    def test_forecast_route_calls_data_model_without_llm(self):
        with patch("web_app.fetch_orders", return_value=synthetic_orders()):
            response = self.client.get("/api/forecast")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["predicted_total"], 115.0)

    def test_ask_uses_model_plan_and_python_calculation(self):
        plan = {"operation": "summary", "state": "OH", "city": None, "buyer": None,
                "total_gt": 100, "total_lt": None, "item": None, "category": None, "reason": None}
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-key"}), \
             patch("web_app.plan_question", return_value=plan), \
             patch("web_app.fetch_orders", return_value=synthetic_orders()):
            response = self.client.post("/api/ask", json={"question": "How many Ohio orders over 100?"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("4 matching orders", response.get_json()["answer"])
        self.assertEqual(len(response.get_json()["evidence"]["orders"]), 4)
        self.assertEqual(response.get_json()["evidence"]["scanned_count"], 30)

    def test_data_quality_endpoint_reports_bad_rows(self):
        raw = ["Order 100: Buyer=Alex; Location=Miami, FL; Total=$25; Items=mouse",
               "Order 100: Buyer=Alex; Location=Miami, FL; Total=$30; Items=mouse"]
        with patch("web_app.fetch_raw_orders", return_value=raw):
            response = self.client.get("/api/data-quality")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "blocked")
        self.assertEqual(response.get_json()["duplicate_ids"], 1)

    def test_rejects_empty_question_before_calling_model(self):
        response = self.client.post("/api/ask", json={"question": ""})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
