"""Compare simple forecasts on held-out orders and saved snapshots."""

from __future__ import annotations

from statistics import mean

from agent import AgentError, Order


def _fit(points: list[tuple[int, float]]) -> tuple[float, float]:
    """Return the intercept and slope for y = intercept + slope * x."""
    x_mean = mean(x for x, _ in points)
    y_mean = mean(y for _, y in points)
    denominator = sum((x - x_mean) ** 2 for x, _ in points)
    if denominator == 0:
        raise AgentError("Cannot fit a trend: all positions are identical")
    slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / denominator
    return y_mean - slope * x_mean, slope


def _compare(points: list[tuple[int, float]]) -> dict:
    if len(points) < 10:
        raise AgentError("At least 10 observations are needed for a train/holdout comparison")
    split = max(2, int(len(points) * 0.8))
    train, holdout = points[:split], points[split:]
    intercept, slope = _fit(train)
    baseline = mean(value for _, value in train)
    latest = train[-1][1]
    # The same future observations test every candidate. None are in training.
    methods = [
        ("linear", "Linear regression", lambda x: max(0, intercept + slope * x)),
        ("mean", "Training mean", lambda x: baseline),
        ("last", "Last observed", lambda x: latest),
    ]
    errors = {name: mean(abs(actual - predict(x)) for x, actual in holdout)
              for name, _, predict in methods}
    final_intercept, final_slope = _fit(points)
    next_position = points[-1][0] + 1
    estimates = {"linear": max(0, final_intercept + final_slope * next_position),
                 "mean": mean(value for _, value in points), "last": points[-1][1]}
    # Prefer the simpler mean if two candidates tie on the held-out set.
    winner = min(errors, key=lambda name: (errors[name], {"mean": 0, "last": 1, "linear": 2}[name]))
    comparisons = [{"id": name, "name": label, "mae": round(errors[name], 2),
                    "next_prediction": round(estimates[name], 2), "winner": name == winner}
                   for name, label, _ in methods]
    return {"comparison": comparisons, "winner": winner,
            "winner_name": next(item["name"] for item in comparisons if item["winner"]),
            "predicted_total": round(estimates[winner], 2),
            "holdout_mae": round(errors["linear"], 2),
            "baseline_mae": round(errors["mean"], 2),
            "last_value_mae": round(errors["last"], 2),
            "training_orders": len(train), "holdout_orders": len(holdout),
            "verdict": ("Linear regression had the lowest held-out error."
                        if winner == "linear" else
                        f"{next(item['name'] for item in comparisons if item['winner'])} beat linear regression on the held-out set."),
            "next_position": next_position}


def forecast_next_order(orders: list[Order]) -> dict:
    try:
        points = sorted((int(order.order_id), float(order.total)) for order in orders)
    except (ValueError, OverflowError) as exc:
        raise AgentError("Forecast needs numeric order IDs") from exc
    if len({order_id for order_id, _ in points}) != len(points):
        raise AgentError("Forecast needs unique numeric order IDs")
    result = _compare(points)
    result["next_order_id"] = result.pop("next_position")
    result["recent_orders"] = [{"order_id": x, "total": round(value, 2)} for x, value in points[-20:]]
    result["caution"] = ("This predicts the next order's total, not revenue from an item. "
                         "Random demo orders may have no useful pattern; check the held-out errors.")
    return result


def forecast_next_snapshot(snapshots: list[dict]) -> dict:
    if len(snapshots) < 10:
        return {"available": False, "needed": 10 - len(snapshots),
                "message": "Save at least 10 distinct snapshots to compare history forecasts."}
    # The list is chronological. Its index is the observation sequence, not a date.
    points = [(index, float(row["total_value"])) for index, row in enumerate(snapshots, start=1)]
    result = _compare(points)
    result["available"] = True
    result["next_snapshot_number"] = result.pop("next_position")
    result["recent_snapshots"] = snapshots[-20:]
    result["caution"] = ("This estimates the total in the next captured dataset. "
                         "The demo API generates a new random sample on each start; its snapshots are not cumulative real-world sales.")
    return result
