"""Standalone demo API matching the challenge's unstructured orders contract.

If you received the original dummy_customer_api.py, you can replace this file
with it. The agent accepts the original's raw_orders response shape.
"""

import random
from datetime import datetime, timedelta

from flask import Flask, jsonify, request

app = Flask(__name__)

BUYERS = ["Sarah Davis", "Mike Liu", "Rachel Turner", "Chris Kim", "Emily Myers", "David Johnson"]
CITIES = ["Columbus, OH", "Cleveland, OH", "Cincinnati, OH", "Austin, TX", "Seattle, WA", "Denver, CO", "Atlanta, GA", "Phoenix, AZ", "Boston, MA", "Miami, FL"]
ITEMS = [
    "laptop", "desktop computer", "gaming pc", "monitor", "keyboard",
    "mouse", "webcam", "microphone", "headphones", "speakers",
    "docking station", "external hard drive", "usb drive", "graphics tablet",
    "router", "network switch", "ethernet cable", "printer", "scanner",
    "office chair", "desk", "notebook", "sticky notes", "coffee maker",
]


def generate_order(order_id: int) -> str:
    buyer = random.choice(BUYERS)
    city = random.choice(CITIES)
    total = round(random.uniform(25.00, 2000.00), 2)
    items = ", ".join(random.sample(ITEMS, random.randint(1, 4)))
    date = (datetime(2025, 10, 1) + timedelta(days=random.randrange(31))).date()
    return (
        f"Order {order_id}: Date={date}; Buyer={buyer}; Location={city}; "
        f"Total=${total:.2f}; Items={items}"
    )


ORDERS = [generate_order(100 + i) for i in range(100)]


@app.get("/api/orders")
def list_orders():
    limit = request.args.get("limit", type=int)
    if limit is not None and limit < 0:
        return jsonify({"error": "limit must be nonnegative"}), 400
    selected = ORDERS if limit is None else ORDERS[:limit]
    return jsonify({"status": "ok", "raw_orders": selected})


@app.get("/api/order/<int:order_id>")
def get_order(order_id: int):
    for order in ORDERS:
        if order.startswith(f"Order {order_id}:"):
            return jsonify({"status": "ok", "raw_order": order})
    return jsonify({"status": "not found"}), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
