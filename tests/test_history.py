import os
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent import Order
from history import HistoryError, get_snapshot, list_snapshots, record_snapshot
from prediction import forecast_next_order, forecast_next_snapshot
from web_app import app


def orders(value):
    return [Order("10", "2026-01-01", "A Buyer", "Denver, CO", Decimal(str(value)), ("mouse",)),
            Order("11", "2026-01-01", "B Buyer", "Columbus, OH", Decimal("10"), ("keyboard",))]


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.sqlite3"

    def test_persists_records_and_deduplicates_reordered_data(self):
        first = record_snapshot(orders(50), path=self.path)
        repeated = record_snapshot(list(reversed(orders(50))), path=self.path)
        second = record_snapshot(orders(60), path=self.path)
        self.assertTrue(first["created"])
        self.assertFalse(repeated["created"])
        self.assertEqual(first["id"], repeated["id"])
        self.assertEqual([row["id"] for row in list_snapshots(path=self.path)], [second["id"], first["id"]])
        self.assertEqual(get_snapshot(first["id"], path=self.path)["orders"][0]["buyer"], "A Buyer")
        self.assertEqual(first["total_value"], "60")

    def test_missing_snapshot_and_empty_data_are_rejected(self):
        with self.assertRaises(HistoryError):
            record_snapshot([], path=self.path)
        with self.assertRaises(HistoryError):
            get_snapshot(999, path=self.path)

    def test_snapshot_forecast_requires_ten_distinct_snapshots(self):
        for value in range(9):
            record_snapshot(orders(value), path=self.path)
        snapshots = list(reversed(list_snapshots(path=self.path)))
        self.assertEqual(forecast_next_snapshot(snapshots)["needed"], 1)
        record_snapshot(orders(9), path=self.path)
        result = forecast_next_snapshot(list(reversed(list_snapshots(path=self.path))))
        self.assertTrue(result["available"])
        self.assertEqual(result["winner"], "linear")
        self.assertEqual(result["predicted_total"], 20.0)
        self.assertEqual(len(result["comparison"]), 3)

    def test_order_comparison_prefers_mean_for_constant_totals(self):
        same = [Order(str(i), None, "Buyer", "Denver, CO", Decimal("45"), ("mouse",)) for i in range(20)]
        result = forecast_next_order(same)
        self.assertEqual(result["winner"], "mean")
        self.assertEqual(result["predicted_total"], 45.0)

    def test_web_history_capture_listing_detail_and_forecast(self):
        client = app.test_client()
        with patch.dict(os.environ, {"ORDER_HISTORY_DB": str(self.path)}), \
             patch("agent.fetch_raw_orders", return_value=[
                 "Order 10: Buyer=A Buyer; Location=Denver, CO; Total=$50; Items=mouse",
                 "Order 11: Buyer=B Buyer; Location=Columbus, OH; Total=$10; Items=keyboard"]):
            saved = client.post("/api/history/capture")
            self.assertEqual(saved.status_code, 200)
            self.assertTrue(saved.get_json()["created"])
            self.assertFalse(client.post("/api/history/capture").get_json()["created"])
            listed = client.get("/api/history").get_json()["snapshots"]
            self.assertEqual(len(listed), 1)
            detail = client.get(f"/api/history/{listed[0]['id']}").get_json()
            self.assertEqual(detail["orders"][0]["buyer"], "A Buyer")
            self.assertEqual(client.get("/api/history/forecast").get_json()["needed"], 9)
            self.assertEqual(client.get("/api/history/999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
