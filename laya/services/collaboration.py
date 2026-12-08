"""Collaborative group trip planning, voting, activity suggestions, and expense splitting."""

from __future__ import annotations

from datetime import datetime, timezone
import secrets
from typing import Any
from uuid import uuid4

from pymongo.database import Database

from laya.db.connection import RecordNotFoundError
from laya.db.operations import get_collab_trip_doc, get_trip, save_collab_trip_doc


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_settlements(members: list[dict[str, Any]], expenses: list[dict[str, Any]]) -> dict[str, Any]:
    names = [m["name"] for m in members] or ["Organizer"]
    balances: dict[str, float] = {n: 0.0 for n in names}
    total_spent = 0.0

    for exp in expenses:
        amt = float(exp.get("amount") or 0.0)
        if amt <= 0:
            continue
        total_spent += amt
        payer = str(exp.get("paid_by") or names[0])
        if payer not in balances:
            balances[payer] = 0.0
        participants = [p for p in (exp.get("split_among") or names) if p] or names
        share = amt / len(participants)
        balances[payer] += amt
        for part in participants:
            balances[part] = balances.get(part, 0.0) - share

    rounded = {k: round(v, 2) for k, v in balances.items()}
    debtors = [[k, -v] for k, v in rounded.items() if v < -0.01]
    creditors = [[k, v] for k, v in rounded.items() if v > 0.01]
    debtors.sort(key=lambda x: x[1], reverse=True)
    creditors.sort(key=lambda x: x[1], reverse=True)

    transfers: list[dict[str, Any]] = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        d_name, d_amt = debtors[i]
        c_name, c_amt = creditors[j]
        pay = round(min(d_amt, c_amt), 2)
        if pay > 0:
            transfers.append({"from": d_name, "to": c_name, "amount": pay})
        debtors[i][1] = round(d_amt - pay, 2)
        creditors[j][1] = round(c_amt - pay, 2)
        if debtors[i][1] <= 0.01:
            i += 1
        if creditors[j][1] <= 0.01:
            j += 1

    return {
        "total_group_spend": round(total_spent, 2),
        "net_balances": rounded,
        "settlements": transfers,
    }


def _require_member_role(collab: dict[str, Any], actor_user_id: str, allowed_roles: tuple[str, ...]) -> dict[str, Any]:
    for member in collab.get("members") or []:
        if str(member.get("user_id")) == actor_user_id:
            if str(member.get("role")) not in allowed_roles:
                raise PermissionError(f"Role '{member.get('role')}' does not permit this action.")
            return member
    raise PermissionError("You must be a member of this shared trip to perform this action.")


def get_or_create_collab_workspace(
    trip_id: str,
    *,
    owner_user_id: str,
    owner_name: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Retrieve or initialize the collaborative workspace for `trip_id`."""
    trip = get_trip(trip_id, db=db)
    if trip is None:
        raise RecordNotFoundError(f"Trip '{trip_id}' was not found.")

    existing = get_collab_trip_doc(trip_id=trip_id, db=db)
    if existing:
        existing["split_summary"] = _compute_settlements(
            existing.get("members") or [],
            existing.get("group_expenses") or [],
        )
        return existing

    code = f"LAYA-{secrets.token_hex(3).upper()}"
    display_owner = (owner_name or str(trip["user_id"])).strip()
    doc = {
        "trip_id": trip_id,
        "owner_id": str(trip["user_id"]),
        "destination": trip.get("destination"),
        "currency": trip.get("currency", "INR"),
        "invite_code": code,
        "members": [
            {
                "user_id": str(trip["user_id"]),
                "name": display_owner,
                "role": "owner",
                "joined_at": _now_iso(),
            }
        ],
        "destination_polls": [
            {
                "option_id": "dest-primary",
                "name": str(trip.get("destination") or "Main Destination"),
                "votes": [str(trip["user_id"])],
            }
        ],
        "activity_suggestions": [],
        "group_expenses": [],
        "updates": [
            {
                "id": str(uuid4())[:8],
                "actor": display_owner,
                "message": f"Created shared group workspace for {trip.get('destination')}.",
                "timestamp": _now_iso(),
            }
        ],
    }
    saved = save_collab_trip_doc(trip_id, doc, db=db)
    saved["split_summary"] = _compute_settlements(saved.get("members") or [], saved.get("group_expenses") or [])
    return saved


def join_collab_by_invite(
    *,
    invite_code: str,
    user_id: str,
    user_name: str | None = None,
    role: str = "editor",
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Join a collaborative trip workspace via invite code."""
    doc = get_collab_trip_doc(invite_code=invite_code, db=db)
    if doc is None:
        raise RecordNotFoundError(f"Invite code '{invite_code}' was not found.")
    clean_role = role if role in {"editor", "viewer"} else "editor"
    members = list(doc.get("members") or [])
    if not any(str(m.get("user_id")) == user_id for m in members):
        display_name = (user_name or user_id).strip()
        members.append({"user_id": user_id, "name": display_name, "role": clean_role, "joined_at": _now_iso()})
        doc["members"] = members
        updates = list(doc.get("updates") or [])
        updates.insert(0, {"id": str(uuid4())[:8], "actor": display_name, "message": f"Joined as {clean_role}.", "timestamp": _now_iso()})
        doc["updates"] = updates[:30]
        doc = save_collab_trip_doc(str(doc["trip_id"]), doc, db=db)
    doc["split_summary"] = _compute_settlements(doc.get("members") or [], doc.get("group_expenses") or [])
    return doc


def vote_destination_option(
    *,
    trip_id: str,
    actor_user_id: str,
    actor_name: str | None,
    destination_name: str,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Add or toggle a vote for a destination option in the collaborative trip poll."""
    doc = get_collab_trip_doc(trip_id=trip_id, db=db)
    if doc is None:
        raise RecordNotFoundError(f"Collaborative workspace not initialized for trip '{trip_id}'.")
    _require_member_role(doc, actor_user_id, ("owner", "editor", "viewer"))

    clean_name = destination_name.strip()
    if not clean_name:
        raise ValueError("destination_name cannot be empty.")

    polls = list(doc.get("destination_polls") or [])
    target = next((p for p in polls if str(p.get("name", "")).lower() == clean_name.lower()), None)
    if target is None:
        target = {"option_id": str(uuid4())[:8], "name": clean_name, "votes": [actor_user_id]}
        polls.append(target)
        action_msg = f"Proposed & voted for '{clean_name}'."
    else:
        votes = list(target.get("votes") or [])
        if actor_user_id in votes:
            votes.remove(actor_user_id)
            action_msg = f"Removed vote for '{target['name']}'."
        else:
            votes.append(actor_user_id)
            action_msg = f"Voted for '{target['name']}'."
        target["votes"] = votes

    doc["destination_polls"] = polls
    updates = list(doc.get("updates") or [])
    updates.insert(0, {"id": str(uuid4())[:8], "actor": actor_name or actor_user_id, "message": action_msg, "timestamp": _now_iso()})
    doc["updates"] = updates[:30]
    saved = save_collab_trip_doc(trip_id, doc, db=db)
    saved["split_summary"] = _compute_settlements(saved.get("members") or [], saved.get("group_expenses") or [])
    return saved


def suggest_collab_activity(
    *,
    trip_id: str,
    actor_user_id: str,
    actor_name: str | None,
    title: str,
    day_number: int = 1,
    notes: str | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Suggest an activity for a shared trip."""
    doc = get_collab_trip_doc(trip_id=trip_id, db=db)
    if doc is None:
        raise RecordNotFoundError(f"Collaborative workspace not initialized for trip '{trip_id}'.")
    _require_member_role(doc, actor_user_id, ("owner", "editor"))

    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Activity suggestion title cannot be empty.")
    suggestions = list(doc.get("activity_suggestions") or [])
    suggestions.insert(
        0,
        {
            "suggestion_id": str(uuid4())[:8],
            "title": clean_title[:200],
            "day_number": max(1, int(day_number)),
            "notes": (notes or "").strip()[:300] or None,
            "suggested_by": actor_name or actor_user_id,
            "upvotes": [actor_user_id],
            "created_at": _now_iso(),
        },
    )
    doc["activity_suggestions"] = suggestions
    updates = list(doc.get("updates") or [])
    updates.insert(0, {"id": str(uuid4())[:8], "actor": actor_name or actor_user_id, "message": f"Suggested Day {day_number}: {clean_title}", "timestamp": _now_iso()})
    doc["updates"] = updates[:30]
    saved = save_collab_trip_doc(trip_id, doc, db=db)
    saved["split_summary"] = _compute_settlements(saved.get("members") or [], saved.get("group_expenses") or [])
    return saved


def add_collab_expense(
    *,
    trip_id: str,
    actor_user_id: str,
    actor_name: str | None,
    title: str,
    amount: float,
    paid_by: str,
    split_among: list[str] | None = None,
    db: Database[Any] | None = None,
) -> dict[str, Any]:
    """Record a shared group expense and recalculate settlement transfers."""
    doc = get_collab_trip_doc(trip_id=trip_id, db=db)
    if doc is None:
        raise RecordNotFoundError(f"Collaborative workspace not initialized for trip '{trip_id}'.")
    _require_member_role(doc, actor_user_id, ("owner", "editor"))

    amt = float(amount)
    if amt <= 0:
        raise ValueError("Shared expense amount must be positive.")
    members = doc.get("members") or []
    default_participants = [m["name"] for m in members] or [paid_by]
    participants = [p.strip() for p in (split_among or default_participants) if p and p.strip()] or default_participants

    expenses = list(doc.get("group_expenses") or [])
    expenses.insert(
        0,
        {
            "expense_id": str(uuid4())[:8],
            "title": title.strip()[:200],
            "amount": round(amt, 2),
            "paid_by": paid_by.strip(),
            "split_among": participants,
            "created_at": _now_iso(),
        },
    )
    doc["group_expenses"] = expenses
    updates = list(doc.get("updates") or [])
    updates.insert(0, {"id": str(uuid4())[:8], "actor": actor_name or actor_user_id, "message": f"Logged shared expense '{title.strip()}' ({amt:,.0f}).", "timestamp": _now_iso()})
    doc["updates"] = updates[:30]
    saved = save_collab_trip_doc(trip_id, doc, db=db)
    saved["split_summary"] = _compute_settlements(saved.get("members") or [], saved.get("group_expenses") or [])
    return saved
