"""Serve the local question page and forecast endpoint."""

import os

from flask import Flask, jsonify, render_template, request

from agent import AgentError, analyze_result, fetch_orders, fetch_raw_orders, get_categories, inspect_raw_orders, plan_question
from category_store import CategoryError, change_item, create_category, delete_category
from history import HistoryError, capture_current_snapshot, get_snapshot, list_snapshots
from prediction import forecast_next_order, forecast_next_snapshot
from saved_checks import list_saved_checks, run_saved_checks

app = Flask(__name__)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/ask")
def ask():
    payload = request.get_json(silent=True)
    question = payload.get("question") if isinstance(payload, dict) else None
    if not isinstance(question, str) or not 0 < len(question.strip()) <= 2000:
        return jsonify({"error": "Enter a question between 1 and 2,000 characters."}), 400
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        return jsonify({"error": "Set OPENROUTER_API_KEY before starting the app."}), 503
    try:
        # A question needs the model's plan. An unsupported plan needs no API data.
        # Use one category snapshot for both planning and calculation.
        categories = get_categories()
        plan = plan_question(question.strip(), key, categories)
        orders = [] if plan["operation"] == "unsupported" else fetch_orders()
        result = analyze_result(orders, plan, categories)
        return jsonify({**result, "matched_operation": plan["operation"]})
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502


@app.get("/api/data-quality")
def data_quality():
    try:
        _, report = inspect_raw_orders(fetch_raw_orders())
        return jsonify(report)
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502


@app.get("/api/forecast")
def forecast():
    # The forecast uses the same order data, but it never calls OpenRouter.
    try:
        return jsonify(forecast_next_order(fetch_orders()))
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502


@app.get("/api/history")
def history_list():
    try:
        return jsonify({"snapshots": list_snapshots()})
    except HistoryError as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/history/forecast")
def history_forecast():
    try:
        return jsonify(forecast_next_snapshot(list(reversed(list_snapshots(limit=1000)))))
    except (HistoryError, AgentError) as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/history/<int:snapshot_id>")
def history_detail(snapshot_id):
    try:
        return jsonify(get_snapshot(snapshot_id))
    except HistoryError as exc:
        return jsonify({"error": str(exc)}), 404 if "not found" in str(exc) else 500


@app.post("/api/history/capture")
def history_capture():
    try:
        return jsonify(capture_current_snapshot())
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502
    except HistoryError as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/categories")
def categories():
    try:
        return jsonify({"categories": get_categories()})
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/products")
def products():
    try:
        items = sorted({item for order in fetch_orders() for item in order.items}, key=str.casefold)
        return jsonify({"items": items})
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502


@app.post("/api/categories")
def add_category():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object with a category name"}), 400
    try:
        return jsonify({"categories": create_category(data.get("name"))})
    except CategoryError as exc:
        return jsonify({"error": str(exc)}), 400


@app.delete("/api/categories")
def remove_category():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object with a category name"}), 400
    try:
        return jsonify({"categories": delete_category(data.get("name"))})
    except CategoryError as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/categories/items")
@app.delete("/api/categories/items")
def edit_category_item():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object with a category and item"}), 400
    try:
        return jsonify({"categories": change_item(data.get("category"), data.get("item"),
                                                    remove=request.method == "DELETE")})
    except CategoryError as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/saved-checks")
def saved_check_list():
    return jsonify({"checks": list_saved_checks()})


@app.post("/api/saved-checks/run")
def saved_check_run():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object with live true or false"}), 400
    if type(data.get("live")) is not bool:
        return jsonify({"error": "Choose live or offline checks"}), 400
    try:
        return jsonify(run_saved_checks(live=data["live"], key=os.getenv("OPENROUTER_API_KEY", "")))
    except AgentError as exc:
        return jsonify({"error": str(exc)}), 502


if __name__ == "__main__":
    try:
        saved = capture_current_snapshot()
        print(f"Order history: {'saved' if saved['created'] else 'found existing'} snapshot #{saved['id']}.")
    except (AgentError, HistoryError) as exc:
        print(f"Could not capture initial order snapshot: {exc}")
    app.run(host="127.0.0.1", port=8000, debug=False)
