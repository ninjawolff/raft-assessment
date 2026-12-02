"""Ask the model what to look for; calculate against the API response locally."""

from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from category_store import CategoryError, change_item, create_category, delete_category, load_categories
from history import HistoryError


MODEL = "openai/gpt-oss-120b:exacto"
API_URL = os.getenv("CUSTOMER_API_URL", "http://127.0.0.1:5001/api/orders")
ROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

FIELD_RE = re.compile(r"\b(date|buyer|location|total|items)\s*[:=]\s*", re.I)
ORDER_ID_RE = re.compile(r"\bOrder\s*#?\s*(\d+)\b", re.I)
STATE_RE = re.compile(r",\s*([A-Z]{2})\s*$")


class AgentError(Exception):
    pass


def get_categories() -> dict[str, list[str]]:
    try:
        return load_categories()
    except CategoryError as exc:
        raise AgentError(str(exc)) from exc


@dataclass(frozen=True)
class Order:
    order_id: str
    date: str | None
    buyer: str
    location: str
    total: Decimal
    items: tuple[str, ...]


def parse_order(raw: str | dict) -> Order:
    """Read one order from the API's text or object format."""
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
        # Items contain commas too, so split at field names instead.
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
        # Decimal keeps comparisons at a dollar boundary exact.
        total = Decimal(str(values.get("total", "")).replace("$", "").replace(",", "").strip())
    except InvalidOperation as exc:
        raise AgentError(f"Order {order_id} has an invalid total") from exc
    if not total.is_finite() or total < 0:
        raise AgentError(f"Order {order_id} has an invalid total")
    return Order(order_id, str(values["date"]) if values.get("date") else None,
                 buyer.strip(), location.strip(), total, tuple(i.strip() for i in items))


def fetch_raw_orders(url: str = API_URL) -> list:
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
    return raw_orders


def inspect_raw_orders(raw_orders: list) -> tuple[list[Order], dict]:
    """Check every record; report problems without hiding them from the UI."""
    orders: list[Order] = []
    seen: set[str] = set()
    errors: list[dict] = []
    malformed = duplicates = 0
    for index, raw in enumerate(raw_orders, start=1):
        try:
            order = parse_order(raw)
        except AgentError as exc:
            malformed += 1
            errors.append({"row": index, "message": str(exc)})
            continue
        if order.order_id in seen:
            duplicates += 1
            errors.append({"row": index, "message": f"Duplicate order ID {order.order_id}"})
            continue
        seen.add(order.order_id)
        orders.append(order)
    report = {
        "status": "blocked" if malformed or duplicates else "ready",
        "total_records": len(raw_orders),
        "valid_unique_records": len(orders),
        "malformed_records": malformed,
        "duplicate_ids": duplicates,
        "errors": errors,
    }
    return orders, report


def fetch_orders(url: str = API_URL) -> list[Order]:
    orders, report = inspect_raw_orders(fetch_raw_orders(url))
    # A skipped bad record could make a count or sum look plausible but wrong.
    if report["status"] != "ready":
        raise AgentError(
            f"Customer data contains {report['malformed_records']} malformed record(s) and "
            f"{report['duplicate_ids']} duplicate ID(s); open Data quality for details."
        )
    return orders


PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "operation": {"type": "string", "enum": ["list", "summary", "unsupported"]},
        "state": {"type": ["string", "null"]},
        "city": {"type": ["string", "null"]},
        "buyer": {"type": ["string", "null"]},
        "total_gt": {"type": ["number", "null"]},
        "total_lt": {"type": ["number", "null"]},
        "item": {"type": ["string", "null"]},
        "category": {"type": ["string", "null"]},
        "reason": {"type": ["string", "null"]},
    },
    "required": ["operation", "state", "city", "buyer", "total_gt", "total_lt", "item", "category", "reason"],
}

SYSTEM_PROMPT = """Translate the user's order question into the JSON query plan schema.
Return only the structured plan. Never invent order facts or do arithmetic.
For 'show/list' choose list; for 'how many', 'total sales', 'volume', or 'sum' choose summary.
For 'over X' use total_gt=X; for 'under X' use total_lt=X (strict comparisons).
For 'Ohio', use state='OH'. Choose a category only from the available names below.
When category is set, leave item null.
Treat an item name as an exact item, not an arbitrary substring. For requests that
cannot be represented with this schema, choose unsupported and give a brief reason.
Use null for absent optional fields. Never infer filters that were not requested."""


def plan_question(question: str, api_key: str, categories: dict[str, list[str]] | None = None) -> dict:
    # Send the question and allowed query shape, never the customer orders.
    categories = get_categories() if categories is None else categories
    schema = deepcopy(PLAN_SCHEMA)
    schema["properties"]["category"]["enum"] = [*categories, None]
    category_names = ", ".join(f"{name} ({name.replace('_', ' ')})" for name in categories) or "none"
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT + "\nAvailable categories: " + category_names},
                     {"role": "user", "content": question}],
        "temperature": 0,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "order_query_plan", "strict": True, "schema": schema}},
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
        return validate_plan(json.loads(content), categories)
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AgentError(f"Model returned an unusable query plan: {exc}") from exc


def validate_plan(plan: object, categories: dict[str, list[str]] | None = None) -> dict:
    # Check the model's reply even when it claims to follow the JSON schema.
    categories = get_categories() if categories is None else categories
    if not isinstance(plan, dict) or set(plan) != set(PLAN_SCHEMA["required"]):
        raise AgentError("Query plan has missing or unexpected fields")
    if plan["operation"] not in ("list", "summary", "unsupported"):
        raise AgentError("Unsupported query operation")
    if plan["category"] is not None and plan["category"] not in categories:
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


def analyze_result(orders: list[Order], plan: dict, categories: dict[str, list[str]] | None = None) -> dict:
    categories = get_categories() if categories is None else categories
    plan = validate_plan(plan, categories)
    category_items = {item.casefold() for item in categories.get(plan["category"], [])} if plan["category"] else set()
    if plan["operation"] == "unsupported":
        return {
            "answer": f"I can't answer that from these order fields: {plan['reason']}",
            "evidence": {"scanned_count": 0, "matched_count": 0, "filters": [],
                         "orders": [], "calculation": "No orders consulted."},
        }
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
        # A search for "mouse" should not also match "mouse pad".
        if plan["item"] and not any(i.casefold() == plan["item"].strip().casefold() for i in order.items):
            continue
        if plan["category"] and not any(i.casefold() in category_items for i in order.items):
            continue
        filtered.append(order)

    filters = []
    if plan["state"]: filters.append(f"state {plan['state'].upper()}")
    if plan["city"]: filters.append(f"city {plan['city']}")
    if plan["buyer"]: filters.append(f"buyer {plan['buyer']}")
    if plan["total_gt"] is not None: filters.append(f"total > ${plan['total_gt']:,.2f}")
    if plan["total_lt"] is not None: filters.append(f"total < ${plan['total_lt']:,.2f}")
    if plan["item"]: filters.append(f"item {plan['item']}")
    if plan["category"]: filters.append(f"category {plan['category'].replace('_', ' ')}")
    heading = f"Filters: {', '.join(filters) if filters else 'none'}."
    evidence = {
        "scanned_count": len(orders), "matched_count": len(filtered),
        "filters": filters,
        "orders": [{"order_id": order.order_id, "buyer": order.buyer,
                    "location": order.location, "total": str(order.total),
                    "items": list(order.items)} for order in filtered],
    }
    if not filtered:
        evidence["calculation"] = "No orders matched the filters."
        return {"answer": f"{heading}\nNo matching orders.", "evidence": evidence}

    if plan["operation"] == "list":
        lines = [f"{heading} {len(filtered)} matching order(s):"]
        for order in filtered:
            lines.append(f"- #{order.order_id} | {order.buyer} | {order.location} | ${order.total:,.2f} | {', '.join(order.items)}")
        evidence["calculation"] = "Listed all matching order IDs."
        return {"answer": "\n".join(lines), "evidence": evidence}

    total = sum((o.total for o in filtered), Decimal("0"))
    evidence["total_order_value"] = str(total)
    if plan["category"] or plan["item"]:
        matching_lines = sum(sum(1 for i in o.items if
            (i.casefold() in category_items if plan["category"] else i.casefold() == plan["item"].strip().casefold()))
            for o in filtered)
        evidence["matching_item_entries"] = matching_lines
        evidence["calculation"] = "Sum of entire matching orders; item prices are unavailable."
        # These dollar values cover whole baskets; the API has no item prices.
        answer = (f"{heading}\n{len(filtered)} matching orders; {matching_lines} matching item entries. "
                  f"Combined value of those entire orders: ${total:,.2f}. "
                  "Item-specific sales revenue cannot be calculated: the API provides only order totals, not item prices.")
        return {"answer": answer, "evidence": evidence}
    evidence["calculation"] = "Sum of totals for all matching orders."
    return {"answer": f"{heading}\n{len(filtered)} matching orders. Total order value: ${total:,.2f}.",
            "evidence": evidence}


def analyze(orders: list[Order], plan: dict, categories: dict[str, list[str]] | None = None) -> str:
    """Keep the string result for callers that only need the answer."""
    return analyze_result(orders, plan, categories)["answer"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask natural-language questions about customer orders")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--quality", action="store_true", help="Check all customer orders for bad or duplicate records")
    modes.add_argument("--forecast", action="store_true", help="Predict the next order total and show holdout errors")
    modes.add_argument("--forecast-history", action="store_true", help="Compare predictions for the next saved snapshot")
    modes.add_argument("--snapshot", action="store_true", help="Save a checked snapshot of the current customer orders")
    modes.add_argument("--history", action="store_true", help="List saved order snapshots")
    modes.add_argument("--history-show", type=int, metavar="ID", help="Show the orders stored in a snapshot")
    modes.add_argument("--checks", action="store_true", help="Run saved questions through OpenRouter and verify the answers")
    modes.add_argument("--checks-offline", action="store_true", help="Verify saved questions without an OpenRouter call")
    modes.add_argument("--categories", action="store_true", help="List product categories and their items")
    modes.add_argument("--products", action="store_true", help="List item names found in the current customer API")
    modes.add_argument("--category-create", metavar="NAME", help="Create a category, e.g. office_supplies")
    modes.add_argument("--category-delete", metavar="NAME", help="Delete a category")
    modes.add_argument("--category-add", nargs=2, metavar=("CATEGORY", "ITEM"), help="Add an item to a category")
    modes.add_argument("--category-remove", nargs=2, metavar=("CATEGORY", "ITEM"), help="Remove an item from a category")
    parser.add_argument("question", nargs="*", help="Question to answer, or omit for interactive mode")
    args = parser.parse_args()
    special_mode = any((args.quality, args.forecast, args.forecast_history, args.snapshot,
                        args.history, args.history_show is not None, args.checks, args.checks_offline,
                        args.categories, args.products, args.category_create, args.category_delete,
                        args.category_add, args.category_remove))
    if special_mode and args.question:
        parser.error("this command does not take a question")
    key = os.getenv("OPENROUTER_API_KEY", "")
    if not key and not (special_mode and not args.checks):
        print("Set OPENROUTER_API_KEY to your OpenRouter key first.", file=sys.stderr)
        return 2

    def answer(question: str) -> None:
        if len(question) > 2000:
            raise AgentError("Question is too long (maximum 2,000 characters)")
        categories = get_categories()
        plan = plan_question(question, key, categories)
        orders = [] if plan["operation"] == "unsupported" else fetch_orders()
        result = analyze_result(orders, plan, categories)
        print(result["answer"])
        ids = ", ".join("#" + row["order_id"] for row in result["evidence"]["orders"])
        print(f"Evidence: {ids or 'no matching order IDs'}; "
              f"{result['evidence']['scanned_count']} orders checked. "
              f"{result['evidence']['calculation']}")

    try:
        if args.snapshot:
            from history import capture_current_snapshot
            result = capture_current_snapshot()
            print(f"{'Saved' if result['created'] else 'Already saved'} snapshot #{result['id']}: "
                  f"{result['order_count']} orders, ${Decimal(result['total_value']):,.2f}, captured {result['captured_at']}.")
            return 0
        if args.history:
            from history import list_snapshots
            rows = list_snapshots()
            if not rows:
                print("No saved snapshots. Use --snapshot to save the current API data.")
            for row in rows:
                print(f"#{row['id']} | {row['captured_at']} | {row['order_count']} orders | "
                      f"${Decimal(row['total_value']):,.2f} total | ${Decimal(row['average_value']):,.2f} average")
            return 0
        if args.history_show is not None:
            from history import get_snapshot
            snapshot = get_snapshot(args.history_show)
            print(f"Snapshot #{snapshot['id']} | {snapshot['captured_at']} | {snapshot['source']}")
            for row in snapshot["orders"]:
                print(f"- #{row['order_id']} | {row['buyer']} | {row['location']} | "
                      f"${Decimal(row['total']):,.2f} | {', '.join(row['items'])}")
            return 0
        if args.forecast_history:
            from history import list_snapshots
            from prediction import forecast_next_snapshot
            result = forecast_next_snapshot(list(reversed(list_snapshots(limit=1000))))
            if not result["available"]:
                print(result["message"])
            else:
                print(f"Next snapshot total estimate: ${result['predicted_total']:,.2f} "
                      f"({result['winner_name']}; held-out MAE comparison)")
                for item in result["comparison"]:
                    print(f"  {item['name']}: MAE ${item['mae']:,.2f}; next ${item['next_prediction']:,.2f}"
                          f"{' (best)' if item['winner'] else ''}")
                print(result["caution"])
            return 0
        if args.categories:
            for name, items in get_categories().items():
                print(f"{name}: {', '.join(items) if items else '(empty)'}")
            return 0
        if args.products:
            for item in sorted({item for order in fetch_orders() for item in order.items}, key=str.casefold):
                print(item)
            return 0
        if args.category_create:
            updated = create_category(args.category_create)
            print(f"Created {args.category_create}. {len(updated)} categories available.")
            return 0
        if args.category_delete:
            delete_category(args.category_delete)
            print(f"Deleted {args.category_delete}.")
            return 0
        if args.category_add:
            name, item = args.category_add
            change_item(name, item)
            print(f"Added {item} to {name}.")
            return 0
        if args.category_remove:
            name, item = args.category_remove
            change_item(name, item, remove=True)
            print(f"Removed {item} from {name}.")
            return 0
        if args.checks or args.checks_offline:
            from saved_checks import run_saved_checks
            report = run_saved_checks(live=args.checks, key=key)
            print(f"Saved question checks ({report['mode']}): {report['passed']}/{report['total']} passed")
            for item in report["results"]:
                print(f"{'PASS' if item['passed'] else 'FAIL'}: {item['name']}")
                if item.get("error"):
                    print(f"  {item['error']}")
                else:
                    for label, passed in item["checks"].items():
                        print(f"  {'OK' if passed else 'FAIL'} {label}")
            return 0 if report["passed"] == report["total"] else 1
        if args.quality:
            _, report = inspect_raw_orders(fetch_raw_orders())
            print(f"Data quality: {report['status']}; {report['total_records']} records received, "
                  f"{report['valid_unique_records']} valid unique orders, "
                  f"{report['malformed_records']} malformed, {report['duplicate_ids']} duplicate IDs.")
            for error in report["errors"]:
                print(f"Row {error['row']}: {error['message']}")
            return 0 if report["status"] == "ready" else 1
        if args.forecast:
            from prediction import forecast_next_order
            result = forecast_next_order(fetch_orders())
            print(f"Predicted total for order #{result['next_order_id']}: ${result['predicted_total']:,.2f} "
                  f"({result['winner_name']})")
            for item in result["comparison"]:
                print(f"  {item['name']}: held-out MAE ${item['mae']:,.2f}; next ${item['next_prediction']:,.2f}"
                      f"{' (best)' if item['winner'] else ''}")
            print(f"Train/holdout orders: {result['training_orders']}/{result['holdout_orders']}. {result['verdict']}")
            print(result["caution"])
            return 0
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
    except (AgentError, CategoryError, HistoryError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
