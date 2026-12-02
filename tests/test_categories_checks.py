import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import category_store
from agent import AgentError, analyze_result, parse_order, plan_question
from category_store import CategoryError, change_item, create_category, delete_category, load_categories
from saved_checks import run_saved_checks
from web_app import app


class CategoryAndSavedCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        override = patch.object(category_store, "USER_FILE", Path(self.temp.name) / "categories.json")
        override.start()
        self.addCleanup(override.stop)

    def test_edits_persist_and_change_the_answer_without_changing_saved_checks(self):
        create_category("office_supplies")
        change_item("office_supplies", "sticky notes")
        categories = load_categories()
        self.assertEqual(categories["office_supplies"], ["sticky notes"])
        order = parse_order("Order 200: Buyer=Alex; Location=Denver, CO; Total=$42; Items=sticky notes")
        plan = {"operation": "summary", "state": None, "city": None, "buyer": None,
                "total_gt": None, "total_lt": None, "item": None,
                "category": "office_supplies", "reason": None}
        self.assertEqual(analyze_result([order], plan, categories)["evidence"]["matched_count"], 1)
        change_item("office_supplies", "sticky notes", remove=True)
        self.assertEqual(analyze_result([order], plan, load_categories())["evidence"]["matched_count"], 0)
        self.assertEqual(run_saved_checks(live=False)["passed"], 2)
        delete_category("office_supplies")
        self.assertNotIn("office_supplies", load_categories())

    def test_duplicate_item_names_are_rejected_case_insensitively(self):
        create_category("office_supplies")
        change_item("office_supplies", "sticky notes")
        with self.assertRaises(CategoryError):
            change_item("office_supplies", "Sticky Notes")

    def test_model_schema_includes_new_category(self):
        create_category("office_supplies")
        empty_plan = {"operation": "summary", "state": None, "city": None, "buyer": None,
                      "total_gt": None, "total_lt": None, "item": None,
                      "category": "office_supplies", "reason": None}
        fake = io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(empty_plan)}}]}).encode())
        with patch("agent.urlopen", return_value=fake) as call:
            result = plan_question("How many office supplies?", "test-key", load_categories())
        payload = json.loads(call.call_args.args[0].data)
        self.assertIn("office_supplies", payload["response_format"]["json_schema"]["schema"]["properties"]["category"]["enum"])
        self.assertEqual(result["category"], "office_supplies")

    def test_saved_checks_report_a_bad_model_plan(self):
        wrong = {"operation": "unsupported", "state": None, "city": None, "buyer": None,
                 "total_gt": None, "total_lt": None, "item": None,
                 "category": None, "reason": "I do not know"}
        with patch("saved_checks.plan_question", return_value=wrong) as model:
            report = run_saved_checks(live=True, key="test-key")
        self.assertEqual(model.call_count, 2)
        self.assertEqual(report["passed"], 0)
        self.assertFalse(report["results"][0]["checks"]["query plan"])

    def test_web_edit_and_check_routes(self):
        client = app.test_client()
        self.assertEqual(client.post("/api/categories", json={"name": "office_supplies"}).status_code, 200)
        self.assertEqual(client.post("/api/categories/items", json={"category": "office_supplies", "item": "sticky notes"}).status_code, 200)
        self.assertEqual(client.get("/api/categories").get_json()["categories"]["office_supplies"], ["sticky notes"])
        self.assertEqual(client.get("/api/saved-checks").status_code, 200)
        self.assertEqual(client.post("/api/saved-checks/run", json={"live": False}).get_json()["passed"], 2)
        self.assertEqual(client.delete("/api/categories/items", json={"category": "office_supplies", "item": "sticky notes"}).status_code, 200)
        self.assertEqual(client.delete("/api/categories", json={"name": "office_supplies"}).status_code, 200)

    def test_product_suggestions_use_current_order_items(self):
        client = app.test_client()
        orders = [parse_order("Order 201: Buyer=Alex; Location=Denver, CO; Total=$42; Items=sticky notes, mouse")]
        with patch("web_app.fetch_orders", return_value=orders):
            response = client.get("/api/products")
        self.assertEqual(response.get_json()["items"], ["mouse", "sticky notes"])


if __name__ == "__main__":
    unittest.main()
