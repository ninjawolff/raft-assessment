"""Turn an order question into a query, then run that query against the API."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MODEL = "openai/gpt-oss-120b:exacto"
API_URL = os.getenv("CUSTOMER_API_URL", "http://127.0.0.1:5001/api/orders")
ROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# The API lists product names, but it doesn't tell us which ones are peripherals.
# Keep that decision here so a category query always means the same thing.
PERIPHERALS = frozenset({
    "monitor", "ultrawide monitor", "keyboard", "mechanical keyboard",
    "mouse", "wireless mouse", "trackball", "webcam", "microphone",
    "headphones", "speakers", "docking station", "graphics tablet",
    "external hard drive", "usb drive", "printer", "laser printer",
    "scanner", "conference phone", "video conferencing camera",
    "projector", "projector screen", "presentation clicker",
})

FIELD_RE = re.compile(r"\b(date|buyer|location|total|items)\s*[:=]\s*", re.I)
ORDER_ID_RE = re.compile(r"\bOrder\s*#?\s*(\d+)\b", re.I)
STATE_RE = re.compile(r",\s*([A-Z]{2})\s*$")


class AgentError(Exception):
    pass


@dataclass(frozen=True)
class Order:
    order_id: str
    date: str | None
    buyer: str
    location: str
    total: Decimal
    items: tuple[str, ...]


def parse_order(raw: str | dict) -> Order:
    """Read one order, whether the API sent text or a JSON object."""
    if isinstance(raw, dict):
        fields = {str(k).lower(): v for k, v in raw.items()}
        id_value = fields.get("order_id", fields.get("id"))
        if id_value is None:
            raise AgentError("Order is missing an ID")
        items = fields.get("items")
        if isinstance(items, str):
            items = [part.strip() for part in items.split(",")]
        if not isinstance(items, list):
            raise AgentError(f"Order {id_value} has no usable items")
        values = {"buyer": fields.get("buyer"), "location": fields.get("location"),
                  "total": fields.get("total"), "items": items, "date": fields.get("date")}
        order_id = str(id_value)
    elif isinstance(raw, str):
        match_id = ORDER_ID_RE.search(raw)
        if not match_id:
            raise AgentError(f"Unrecognized order ID: {raw[:100]}")
        order_id = match_id.group(1)
        # Items contain commas too, so split the record at field names instead.
        matches = list(FIELD_RE.finditer(raw))
        values = {}
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
            value = raw[match.end():end].strip(" \t\r\n;,|")
            values[match.group(1).lower()] = value
        if "items" in values:
            values["items"] = [s.strip(" \t;|") for s in values["items"].split(",")]
    else:
        raise AgentError("Expected order text or an order object")

    buyer, location, items = values.get("buyer"), values.get("location"), values.get("items")
    if not isinstance(buyer, str) or not buyer.strip():
        raise AgentError(f"Order {order_id} has no buyer")
    if not isinstance(location, str) or not location.strip():
        raise AgentError(f"Order {order_id} has no location")
    if not isinstance(items, list) or not items or not all(isinstance(i, str) and i.strip() for i in items):
        raise AgentError(f"Order {order_id} has no usable items")
    try:
        # Decimal keeps comparisons at a dollar boundary exact (e.g. $500.00).
        total = Decimal(str(values.get("total", "")).replace("$", "").replace(",", "").strip())
    except InvalidOperation as exc:
        raise AgentError(f"Order {order_id} has an invalid total") from exc
    if not total.is_finite() or total < 0:
        raise AgentError(f"Order {order_id} has an invalid total")
    return Order(order_id, str(values["date"]) if values.get("date") else None,
                 buyer.strip(), location.strip(), total, tuple(i.strip() for i in items))


def fetch_orders(url: str = API_URL) -> list[Order]:
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            payload = json.load(response)
    except (URLError, TimeoutError, ValueError) as exc:
        raise AgentError(f"Could not fetch customer orders: {exc}") from exc
    if isinstance(payload, dict):
        raw_orders = payload.get("raw_orders", payload.get("orders"))
    else:
        raw_orders = payload
    if not isinstance(raw_orders, list):
        raise AgentError("Customer API did not return an orders list")
    # One missing order could make a count or sum look plausible but wrong.
    orders = [parse_order(raw) for raw in raw_orders]
    if len({order.order_id for order in orders}) != len(orders):
        raise AgentError("Customer API returned duplicate order IDs")
    return orders


PLAN_SCHEMA = {
    # The model chooses filters; it never sends Python expressions to execute.
    "type": "object", "additionalProperties": False,
    "properties": {
        "operation": {"type": "string", "enum": ["list", "summary", "unsupported"]},
        "state": {"type": ["string", "null"]},
        "city": {"type": ["string", "null"]},
        "buyer": {"type": ["string", "null"]},
        "total_gt": {"type": ["number", "null"]},
        "total_lt": {"type": ["number", "null"]},
        "item": {"type": ["string", "null"]},
        "category": {"type": ["string", "null"], "enum": ["computer_peripherals", None]},
        "reason": {"type": ["string", "null"]},
    },
    "required": ["operation", "state", "city", "buyer", "total_gt", "total_lt", "item", "category", "reason"],
}

SYSTEM_PROMPT = """Translate the user's order question into the JSON query plan schema.
Return only the structured plan. Never invent order facts or do arithmetic.
For 'show/list' choose list; for 'how many', 'total sales', 'volume', or 'sum' choose summary.
For 'over X' use total_gt=X; for 'under X' use total_lt=X (strict comparisons).
For 'Ohio', use state='OH'. For computer peripherals use category='computer_peripherals'.
When category is set, leave item null.
Treat an item name as an exact item, not an arbitrary substring. For requests that
cannot be represented with this schema, choose unsupported and give a brief reason.
Use null for absent optional fields. Never infer filters that were not requested."""


def plan_question(question: str, api_key: str) -> dict:
    # Only the question goes to OpenRouter. Order data stays with the local API.
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": question}],
        "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "order_query_plan", "strict": True, "schema": PLAN_SCHEMA}},
        "provider": {"require_parameters": True},
    }
    req = Request(ROUTER_URL, data=json.dumps(payload).encode(), method="POST",
                  headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=60) as response:
            answer = json.load(response)
    except HTTPError as exc:
        detail = exc.read(300).decode("utf-8", errors="replace")
        raise AgentError(f"OpenRouter returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise AgentError(f"OpenRouter request failed: {exc}") from exc
    try:
        content = answer["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("Model returned non-text content")
        return validate_plan(json.loads(content))
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AgentError(f"Model returned an unusable query plan: {exc}") from exc


def validate_plan(plan: object) -> dict:
    # Even a schema-constrained response gets checked before it touches data.
    if not isinstance(plan, dict) or set(plan) != set(PLAN_SCHEMA["required"]):
        raise AgentError("Query plan has missing or unexpected fields")
    if plan["operation"] not in ("list", "summary", "unsupported"):
        raise AgentError("Unsupported query operation")
    if plan["category"] not in (None, "computer_peripherals"):
        raise AgentError("Unknown category")
    if plan["category"] and plan["item"] is not None:
        raise AgentError("Specify either an item or a category")
    for field in ("state", "city", "buyer", "item", "reason"):
        if plan[field] is not None and (not isinstance(plan[field], str) or len(plan[field]) > 120):
            raise AgentError(f"Invalid {field} in query plan")
    if plan["state"] is not None and not re.fullmatch("[A-Za-z]{2}", plan["state"]):
        raise AgentError("State must use a two-letter abbreviation")
    for field in ("total_gt", "total_lt"):
        number = plan[field]
        if number is not None and (type(number) not in (int, float) or not 0 <= number <= 1e12):
            raise AgentError(f"Invalid {field} in query plan")
    if plan["total_gt"] is not None and plan["total_lt"] is not None and plan["total_gt"] >= plan["total_lt"]:
        raise AgentError("Total bounds are contradictory")
    if plan["operation"] == "unsupported" and not plan["reason"]:
        raise AgentError("Missing explanation for unsupported question")
    return plan


def analyze(orders: list[Order], plan: dict) -> str:
    plan = validate_plan(plan)
    if plan["operation"] == "unsupported":
        return f"I can't answer that from these order fields: {plan['reason']}"
    filtered = []
    for order in orders:
        state = STATE_RE.search(order.location)
        if plan["state"] and (not state or state.group(1).upper() != plan["state"].upper()):
            continue
        if plan["city"] and order.location.rsplit(",", 1)[0].casefold() != plan["city"].strip().casefold():
            continue
        if plan["buyer"] and order.buyer.casefold() != plan["buyer"].strip().casefold():
            continue
        if plan["total_gt"] is not None and order.total <= Decimal(str(plan["total_gt"])):
            continue
        if plan["total_lt"] is not None and order.total >= Decimal(str(plan["total_lt"])):
            continue
        # Match a whole item name: "mouse" shouldn't match "mouse pad".
        if plan["item"] and not any(i.casefold() == plan["item"].strip().casefold() for i in order.items):
            continue
        if plan["category"] == "computer_peripherals" and not any(i.casefold() in PERIPHERALS for i in order.items):
            continue
        filtered.append(order)

    filters = []
    if plan["state"]: filters.append(f"state {plan['state'].upper()}")
    if plan["city"]: filters.append(f"city {plan['city']}")
    if plan["buyer"]: filters.append(f"buyer {plan['buyer']}")
    if plan["total_gt"] is not None: filters.append(f"total > ${plan['total_gt']:,.2f}")
    if plan["total_lt"] is not None: filters.append(f"total < ${plan['total_lt']:,.2f}")
    if plan["item"]: filters.append(f"item {plan['item']}")
    if plan["category"]: filters.append("category computer peripherals")
    heading = f"Filters: {', '.join(filters) if filters else 'none'}."
    if not filtered:
        return f"{heading}\nNo matching orders."

    if plan["operation"] == "list":
        lines = [f"{heading} {len(filtered)} matching order(s):"]
        for order in filtered:
            lines.append(f"- #{order.order_id} | {order.buyer} | {order.location} | ${order.total:,.2f} | {', '.join(order.items)}")
        return "\n".join(lines)

    total = sum((o.total for o in filtered), Decimal("0"))
    if plan["category"] or plan["item"]:
        # There's no per-item price, so this is the value of matching baskets.
        # Keep the item count separate from that full-order dollar amount.
        matching_lines = sum(sum(1 for i in o.items if
            (i.casefold() in PERIPHERALS if plan["category"] else i.casefold() == plan["item"].strip().casefold()))
            for o in filtered)
        return (f"{heading}\n{len(filtered)} matching orders; {matching_lines} matching item entries. "
                f"Combined value of those entire orders: ${total:,.2f}. "
                "Item-specific sales revenue cannot be calculated: the API provides only order totals, not item prices.")
    return f"{heading}\n{len(filtered)} matching orders. Total order value: ${total:,.2f}."


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask natural-language questions about customer orders")
    parser.add_argument("question", nargs="*", help="Question to answer, or omit for interactive mode")
    args = parser.parse_args()
    key = os.getenv("OPENROUTER_API_KEY", "")
    if not key:
        print("Set OPENROUTER_API_KEY to your OpenRouter key first.", file=sys.stderr)
        return 2

    def answer(question: str) -> None:
        if len(question) > 2000:
            raise AgentError("Question is too long (maximum 2,000 characters)")
        plan = plan_question(question, key)
        if plan["operation"] == "unsupported":
            print(analyze([], plan))
        else:
            print(analyze(fetch_orders(), plan))

    try:
        if args.question:
            answer(" ".join(args.question))
        else:
            print("Order agent ready. Ask a question, or type 'exit'.")
            while True:
                try:
                    question = input("orders> ").strip()
                except (KeyboardInterrupt, EOFError):
                    print()
                    break
                if question.lower() in {"exit", "quit"}:
                    break
                if question:
                    try:
                        answer(question)
                    except AgentError as exc:
                        print(f"Error: {exc}", file=sys.stderr)
    except AgentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
