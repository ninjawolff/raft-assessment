"""Serve the local question page and forecast endpoint."""

import os

from flask import Flask, jsonify, render_template, request

from agent import AgentError, analyze_result, fetch_orders, fetch_raw_orders, inspect_raw_orders, plan_question
from prediction import forecast_next_order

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
        plan = plan_question(question.strip(), key)
        orders = [] if plan["operation"] == "unsupported" else fetch_orders()
        result = analyze_result(orders, plan)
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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=False)
