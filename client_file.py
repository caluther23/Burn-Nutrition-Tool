"""
client_file.py
--------------
The saved client file: a profile plus a dated history of every plan generated
for that client.

There is no database behind the app. The trainer downloads this file after a
session and loads it at the start of the next one, which keeps member data on
the trainer's own machine while still letting the app show what has changed
since the last plan.

File shape (version 2):

    {
      "version": 2,
      "profile": { ...ClientProfile fields... },
      "history": [ { "date": "2026-11-30", "weight_lbs": 172.4, ... }, ... ]
    }

Version 1 files were a bare profile dict; they still load, with empty history.
"""

from __future__ import annotations

import datetime
from typing import Optional

from nutrition_core import PREGNANCY_GOAL, ClientProfile, NutritionPlan

FILE_VERSION = 2

# Fields compared between two snapshots: (key, label, unit, decimals)
COMPARE_FIELDS = [
    ("weight_lbs", "Weight", "lbs", 1),
    ("target_calories", "Calories", "cal", 0),
    ("protein_g", "Protein", "g", 0),
    ("fat_g", "Fat", "g", 1),
    ("carb_g", "Carbs", "g", 1),
]


def _iso(value) -> Optional[str]:
    """Return a valid ISO date string, or None."""
    try:
        return datetime.date.fromisoformat(str(value)).isoformat()
    except (TypeError, ValueError):
        return None


def plan_snapshot(profile: ClientProfile, plan: NutritionPlan) -> dict:
    """The dated record of one generated plan."""
    return {
        "date": _iso(profile.plan_date) or datetime.date.today().isoformat(),
        "weight_lbs": profile.weight_lbs,
        "goal_weight_lbs": profile.goal_weight_lbs,
        "primary_goal": PREGNANCY_GOAL if profile.is_pregnant else profile.primary_goal,
        "fat_loss_type": profile.fat_loss_type if profile.primary_goal == "Fat Loss" else None,
        "life_stage": plan.life_stage,
        "trimester": plan.trimester,
        "activity_level": profile.activity_level,
        "bmr": round(plan.bmr),
        "tdee": plan.tdee,
        "target_calories": plan.target_calories,
        "protein_g": plan.protein_g,
        "fat_g": plan.fat_g,
        "carb_g": plan.carb_g,
        "protein_overridden": plan.protein_overridden,
    }


def clean_history(raw) -> list[dict]:
    """Keep only well-formed snapshots, oldest first, one per date."""
    by_date: dict[str, dict] = {}
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            date = _iso(entry.get("date"))
            try:
                weight = float(entry.get("weight_lbs"))
                calories = int(entry.get("target_calories"))
            except (TypeError, ValueError):
                continue
            if date is None:
                continue
            by_date[date] = {**entry, "date": date, "weight_lbs": weight,
                             "target_calories": calories}
    return [by_date[d] for d in sorted(by_date)]


def parse_client_file(data) -> tuple[ClientProfile, list[dict]]:
    """Read a saved file. Accepts the current shape and the older bare profile."""
    if not isinstance(data, dict):
        raise ValueError("This does not look like a saved client file.")

    if isinstance(data.get("profile"), dict):
        profile = ClientProfile.from_dict(data["profile"])
        history = clean_history(data.get("history"))
    else:
        if not any(k in data for k in ("client_name", "weight_lbs", "primary_goal")):
            raise ValueError("This does not look like a saved client file.")
        profile = ClientProfile.from_dict(data)
        history = []
    return profile, history


def merge_history(history: list[dict], snapshot: dict) -> list[dict]:
    """Add a snapshot; a second save on the same date replaces the first."""
    merged = {entry["date"]: entry for entry in clean_history(history)}
    merged[snapshot["date"]] = snapshot
    return [merged[d] for d in sorted(merged)]


def build_client_file(profile: ClientProfile, plan: NutritionPlan,
                      history: Optional[list[dict]] = None) -> dict:
    """The dict written to disk when the trainer saves a client."""
    return {
        "version": FILE_VERSION,
        "profile": profile.to_dict(),
        "history": merge_history(history or [], plan_snapshot(profile, plan)),
    }


def previous_snapshot(history: Optional[list[dict]], plan_date: str) -> Optional[dict]:
    """The most recent saved plan from BEFORE this plan's date, if any."""
    today = _iso(plan_date) or datetime.date.today().isoformat()
    earlier = [e for e in clean_history(history or []) if e["date"] < today]
    return earlier[-1] if earlier else None


def compare_snapshots(previous: dict, current: dict) -> list[dict]:
    """Field-by-field change between two snapshots, for display."""
    rows = []
    for key, label, unit, decimals in COMPARE_FIELDS:
        try:
            before = float(previous[key])
            after = float(current[key])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append({
            "key": key, "label": label, "unit": unit, "decimals": decimals,
            "before": before, "after": after, "change": round(after - before, decimals),
        })
    return rows


def days_between(earlier_iso: str, later_iso: str) -> int:
    try:
        return (datetime.date.fromisoformat(later_iso)
                - datetime.date.fromisoformat(earlier_iso)).days
    except (TypeError, ValueError):
        return 0
