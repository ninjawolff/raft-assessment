"""Estimate the next order total from the sequence of previous orders."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean

from agent import AgentError, Order


@dataclass(frozen=True)
class Forecast:
    next_order_id: int
    predicted_total: float
    holdout_mae: float
    baseline_mae: float
    training_orders: int
    holdout_orders: int
    recent_orders: list[dict]

    def as_dict(self) -> dict:
        return {
            "next_order_id": self.next_order_id,
            "predicted_total": round(self.predicted_total, 2),
            "holdout_mae": round(self.holdout_mae, 2),
            "baseline_mae": round(self.baseline_mae, 2),
            "training_orders": self.training_orders,
            "holdout_orders": self.holdout_orders,
            "recent_orders": self.recent_orders,
            "method": "ordinary least squares on numeric order ID and order total",
            "caution": (
                "This is an illustrative forecast of the next order's total, not an item revenue forecast. "
                "Randomly generated orders may have no predictive trend. "
                "Compare holdout error with the constant-mean baseline."
            ),
        }


def _fit(points: list[tuple[int, float]]) -> tuple[float, float]:
    """Fit y = intercept + slope * x."""
    x_mean = mean(x for x, _ in points)
    y_mean = mean(y for _, y in points)
    denominator = sum((x - x_mean) ** 2 for x, _ in points)
    if denominator == 0:
        raise AgentError("Cannot fit a trend: all order IDs are identical")
    slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / denominator
    return y_mean - slope * x_mean, slope


def forecast_next_order(orders: list[Order]) -> dict:
    if len(orders) < 10:
        raise AgentError("At least 10 orders are needed for a train/holdout forecast")
    try:
        points = sorted((int(order.order_id), float(order.total)) for order in orders)
    except (ValueError, OverflowError) as exc:
        raise AgentError("Forecast needs numeric order IDs") from exc
    if len({order_id for order_id, _ in points}) != len(points):
        raise AgentError("Forecast needs unique numeric order IDs")

    # Check the model on the latest orders, which it hasn't trained on.
    split = max(2, int(len(points) * 0.8))
    train, holdout = points[:split], points[split:]
    intercept, slope = _fit(train)
    baseline = mean(y for _, y in train)

    def predict(x: int) -> float:
        # A negative order total isn't useful, even if the fitted line crosses zero.
        return max(0.0, intercept + slope * x)

    holdout_mae = mean(abs(y - predict(x)) for x, y in holdout)
    baseline_mae = mean(abs(y - baseline) for _, y in holdout)
    # Once we've measured the error, use all orders for the next estimate.
    final_intercept, final_slope = _fit(points)
    next_id = points[-1][0] + 1
    next_total = max(0.0, final_intercept + final_slope * next_id)
    return Forecast(
        next_order_id=next_id,
        predicted_total=next_total,
        holdout_mae=holdout_mae,
        baseline_mae=baseline_mae,
        training_orders=len(train),
        holdout_orders=len(holdout),
        recent_orders=[{"order_id": x, "total": round(y, 2)} for x, y in points[-20:]],
    ).as_dict()
