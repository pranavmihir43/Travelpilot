"""Smart travel budget optimizer, category allocator, and expense tracker."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from laya.services.currency import currency_symbol, normalize_currency

BUDGET_CATEGORIES: tuple[str, ...] = (
    "flights",
    "hotels",
    "food",
    "transportation",
    "activities",
    "shopping",
    "emergency",
)

CATEGORY_LABELS: dict[str, str] = {
    "flights": "Flights",
    "hotels": "Hotels & Stays",
    "food": "Food & Dining",
    "transportation": "Local & Intercity Transport",
    "activities": "Activities & Entry Tickets",
    "shopping": "Shopping & Souvenirs",
    "emergency": "Emergency Buffer",
}

_BASE_WEIGHTS: dict[str, float] = {
    "flights": 0.22,
    "hotels": 0.30,
    "food": 0.18,
    "transportation": 0.10,
    "activities": 0.10,
    "shopping": 0.05,
    "emergency": 0.05,
}


def _round_money(amount: float, currency: str) -> float:
    curr = normalize_currency(currency)
    decimals = 0 if curr in {"JPY", "KRW", "INR"} else 2
    val = round(float(amount), decimals)
    return int(val) if decimals == 0 else val


def compute_smart_budget_allocation(
    *,
    total_budget: float,
    days: int,
    currency: str = "INR",
    destination: str = "",
    preferences: list[str] | None = None,
    preferred_transport: str | None = None,
    accommodation_preference: str | None = None,
    travellers: int = 1,
    expenses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute a realistic 7-category estimated budget distribution and variance summary.

    All allocated amounts are clearly marked as planning estimates, never confirmed live prices.
    """
    curr = normalize_currency(currency)
    sym = currency_symbol(curr)
    safe_budget = max(1.0, float(total_budget))
    safe_days = max(1, int(days))
    nights = max(1, safe_days - 1) if safe_days > 1 else 1
    safe_travellers = max(1, int(travellers))

    weights = dict(_BASE_WEIGHTS)
    prefs = {p.strip().lower() for p in (preferences or []) if p and p.strip()}
    trans = (preferred_transport or "").strip().lower()
    accom = (accommodation_preference or "").strip().lower()
    dest_lower = destination.strip().lower()

    # Adjust transport weights based on mode choice
    if trans in {"trains", "train", "buses", "bus", "car_rental", "road"}:
        weights["flights"] = 0.0
        weights["transportation"] += 0.18
        weights["hotels"] += 0.02
        weights["activities"] += 0.02
    elif safe_days <= 2:
        weights["flights"] = 0.20
        weights["hotels"] = 0.28

    # Adjust based on accommodation tier
    if accom in {"luxury", "resort"} or "luxury" in prefs:
        weights["hotels"] += 0.08
        weights["food"] += 0.03
        weights["shopping"] -= 0.01
        weights["flights"] = max(0.12, weights["flights"] - 0.05)
    elif accom in {"budget", "hostel"}:
        saved = 0.10
        weights["hotels"] = max(0.16, weights["hotels"] - saved)
        weights["activities"] += 0.05
        weights["food"] += 0.03
        weights["transportation"] += 0.02

    # Adjust based on experiential travel preferences
    if prefs & {"adventure", "mountains", "nature", "photography"}:
        weights["activities"] += 0.05
        weights["transportation"] += 0.03
        weights["shopping"] = max(0.02, weights["shopping"] - 0.03)
    if prefs & {"food exploration", "food"}:
        weights["food"] += 0.06
        weights["shopping"] = max(0.02, weights["shopping"] - 0.02)
    if prefs & {"shopping"}:
        weights["shopping"] += 0.08
    if any(k in dest_lower for k in ("sikkim", "ladakh", "leh", "spiti", "manali", "munnar")):
        weights["transportation"] += 0.04  # Mountain road transfers take a larger share

    # Normalize so weights sum cleanly to 1.0
    total_weight = sum(max(0.0, w) for w in weights.values()) or 1.0
    normalized_weights = {k: max(0.0, v) / total_weight for k, v in weights.items()}

    # Tally logged actual expenses per category and day
    actual_by_cat: dict[str, float] = {k: 0.0 for k in BUDGET_CATEGORIES}
    actual_by_day: dict[int, float] = {}
    paid_by_member: dict[str, float] = {}
    expense_rows = list(expenses or [])
    for exp in expense_rows:
        cat = str(exp.get("category") or "activities").strip().lower()
        if cat not in actual_by_cat:
            cat = "activities"
        amt = float(exp.get("amount") or 0.0)
        actual_by_cat[cat] += amt
        day_num = int(exp.get("day_number") or 1)
        actual_by_day[day_num] = actual_by_day.get(day_num, 0.0) + amt
        payer = str(exp.get("paid_by") or "Organizer").strip() or "Organizer"
        paid_by_member[payer] = paid_by_member.get(payer, 0.0) + amt

    categories_detail: list[dict[str, Any]] = []
    allocated_running = 0.0
    for idx, cat in enumerate(BUDGET_CATEGORIES):
        if idx == len(BUDGET_CATEGORIES) - 1:
            est_amt = _round_money(max(0.0, safe_budget - allocated_running), curr)
        else:
            est_amt = _round_money(safe_budget * normalized_weights[cat], curr)
            allocated_running += est_amt
        act_amt = _round_money(actual_by_cat[cat], curr)
        pct_used = round((act_amt / est_amt) * 100.0, 1) if est_amt > 0 else (100.0 if act_amt > 0 else 0.0)
        categories_detail.append(
            {
                "category": cat,
                "label": CATEGORY_LABELS[cat],
                "share_pct": round(normalized_weights[cat] * 100.0, 1),
                "estimated": est_amt,
                "actual": act_amt,
                "remaining": _round_money(est_amt - act_amt, curr),
                "percent_used": pct_used,
                "status": "over_budget" if act_amt > est_amt else ("near_limit" if pct_used >= 80.0 else "on_track"),
                "is_estimate": True,
            }
        )

    total_actual = _round_money(sum(actual_by_cat.values()), curr)
    total_remaining = _round_money(safe_budget - total_actual, curr)
    utilization_pct = round((total_actual / safe_budget) * 100.0, 1)

    alerts: list[dict[str, str]] = []
    if total_actual > safe_budget:
        alerts.append(
            {
                "level": "critical",
                "message": f"Actual expenses ({sym}{total_actual:,.0f}) exceed your total budget ({sym}{safe_budget:,.0f}).",
            }
        )
    elif utilization_pct >= 80.0:
        alerts.append(
            {
                "level": "warning",
                "message": f"You have used {utilization_pct}% of your total trip budget.",
            }
        )

    for c_row in categories_detail:
        if c_row["status"] == "over_budget" and c_row["actual"] > 0:
            alerts.append(
                {
                    "level": "warning",
                    "message": f"{c_row['label']} spending exceeded target ({sym}{c_row['actual']:,.0f} vs estimated {sym}{c_row['estimated']:,.0f}).",
                }
            )

    suggestions: list[str] = []
    if safe_travellers > 1:
        suggestions.append(
            f"Splitting shared stays and cabs across {safe_travellers} travelers lowers your per-person cost to ~{sym}{_round_money(safe_budget / safe_travellers, curr):,.0f}."
        )
    if trans in {"", "flights", "all"} and weights["flights"] > 0.15:
        suggestions.append("Booking mid-week flights or comparing overnight trains can trim 15–25% of transit cost.")
    if accom not in {"budget", "hostel"}:
        suggestions.append("Choosing boutique homestays or verified guesthouses outside city cores saves ~20% on accommodation.")
    suggestions.append("Keep the 5%+ emergency buffer untouched for mountain weather delays or last-minute local permits.")

    cat_map = {row["category"]: row for row in categories_detail}
    stay_total = float(cat_map["hotels"]["estimated"])
    food_total = float(cat_map["food"]["estimated"])
    act_total = float(cat_map["activities"]["estimated"] + cat_map["transportation"]["estimated"])

    return {
        "currency": curr,
        "currency_symbol": sym,
        "total_budget": _round_money(safe_budget, curr),
        "total_actual": total_actual,
        "total_remaining": total_remaining,
        "utilization_pct": utilization_pct,
        "days": safe_days,
        "nights": nights,
        "travellers": safe_travellers,
        "per_person_budget": _round_money(safe_budget / safe_travellers, curr),
        "per_person_actual": _round_money(total_actual / safe_travellers, curr),
        # Backwards-compatible summary keys used by existing endpoints/UI
        "stay_total": stay_total,
        "nightly_stay_budget": _round_money(stay_total / nights, curr),
        "food_total": food_total,
        "daily_food_budget": _round_money(food_total / safe_days, curr),
        "activity_total": _round_money(act_total, curr),
        "daily_activity_budget": _round_money(act_total / safe_days, curr),
        "categories": categories_detail,
        "daily_actual": {str(k): _round_money(v, curr) for k, v in sorted(actual_by_day.items())},
        "group_split": {
            "travellers": safe_travellers,
            "equal_share_of_actual": _round_money(total_actual / safe_travellers, curr),
            "paid_by_member": {k: _round_money(v, curr) for k, v in paid_by_member.items()},
        },
        "expenses": expense_rows,
        "alerts": alerts,
        "optimization_suggestions": suggestions,
        "is_estimate": True,
        "estimate_disclaimer": "All category targets are AI planning estimates based on your inputs—not confirmed live ticket or hotel prices.",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def make_expense_entry(
    *,
    category: str,
    title: str,
    amount: float,
    day_number: int = 1,
    paid_by: str = "Organizer",
    notes: str | None = None,
) -> dict[str, Any]:
    """Validate and construct a new expense ledger item."""
    clean_cat = category.strip().lower()
    if clean_cat not in BUDGET_CATEGORIES:
        raise ValueError(f"category must be one of: {', '.join(BUDGET_CATEGORIES)}")
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Expense title cannot be empty.")
    amt = float(amount)
    if amt <= 0:
        raise ValueError("Expense amount must be greater than zero.")
    return {
        "expense_id": str(uuid4()),
        "category": clean_cat,
        "title": clean_title[:200],
        "amount": round(amt, 2),
        "day_number": max(1, int(day_number)),
        "paid_by": (paid_by or "Organizer").strip()[:80],
        "notes": (notes or "").strip()[:400] or None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
