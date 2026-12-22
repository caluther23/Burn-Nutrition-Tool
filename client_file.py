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

from nutrition_core import (
    GAIN_GOALS, LIFE_STAGE_PREGNANT, LOSS_GOALS, PREGNANCY_GOAL, TIMEFRAME_RATES,
    ClientProfile, NutritionPlan,
)

FILE_VERSION = 2

# A weight trend needs at least this many weigh-ins before it is worth drawing;
# two points are just a straight line.
MIN_CHART_POINTS = 3

# Weekly pace is only reported once at least this many days separate two plans.
# Day-to-day scale noise swamps real change over anything shorter.
MIN_PACE_DAYS = 7

# Goals where the scale is expected to stay roughly where it is.
STEADY_GOALS = {"Maintenance", "Body Recomposition"}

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
        "floor_applied": plan.floor_applied,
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


# ============================================================
#  PROGRESS OVER TIME  (display only — nothing here feeds a plan)
# ============================================================

def weight_series(history: Optional[list[dict]], current: dict) -> list[dict]:
    """Every weigh-in up to and including the current plan, oldest first.

    The current plan always supplies the last point. A saved plan from the
    same date is replaced by it, and anything dated later is left out.
    """
    today = _iso(current.get("date")) or datetime.date.today().isoformat()
    points = [{"date": e["date"], "weight_lbs": e["weight_lbs"]}
              for e in clean_history(history or []) if e["date"] < today]
    points.append({"date": today, "weight_lbs": float(current["weight_lbs"])})
    return points


def expected_weekly_pace(snapshot: Optional[dict]) -> Optional[float]:
    """Signed lbs/week a saved plan was built around, or None if it has no rate.

    Uses the same planning rates as the goal timeframe estimate, so the app
    never states two different expectations for the same plan.
    """
    if not snapshot or snapshot.get("life_stage") == LIFE_STAGE_PREGNANT:
        return None
    if snapshot.get("floor_applied"):
        return None  # the calorie floor changed the plan; the usual rate no longer applies
    goal = snapshot.get("primary_goal")
    if goal in STEADY_GOALS:
        return 0.0
    rate = TIMEFRAME_RATES.get(goal)
    if rate is None:
        return None
    return -rate if goal in LOSS_GOALS else rate


def progress_summary(history: Optional[list[dict]], current: dict) -> Optional[dict]:
    """Everything the Progress tab and the report say about change over time.

    Returns None when there is no earlier plan to compare against.
    """
    series = weight_series(history, current)
    if len(series) < 2:
        return None

    earlier = [e for e in clean_history(history or []) if e["date"] < series[-1]["date"]]
    first, previous = earlier[0], earlier[-1]
    weight_now = series[-1]["weight_lbs"]
    pregnant_now = current.get("life_stage") == LIFE_STAGE_PREGNANT

    total_days = days_between(first["date"], series[-1]["date"])
    last_days = days_between(previous["date"], series[-1]["date"])
    total_change = round(weight_now - first["weight_lbs"], 1)
    last_change = round(weight_now - previous["weight_lbs"], 1)

    # ---- Pace since the last plan, against what that plan was built around ----
    pace = expected = None
    if not pregnant_now and previous.get("life_stage") != LIFE_STAGE_PREGNANT:
        if last_days >= MIN_PACE_DAYS:
            pace = round(last_change / (last_days / 7), 2)
        expected = expected_weekly_pace(previous)

    # ---- Share of the way from the starting weight to the current goal weight ----
    goal_weight = pct = done = span = None
    goal = current.get("primary_goal")
    if not pregnant_now and goal in (LOSS_GOALS | GAIN_GOALS):
        try:
            goal_weight = float(current.get("goal_weight_lbs"))
        except (TypeError, ValueError):
            goal_weight = None
    if goal_weight is not None:
        start = first["weight_lbs"]
        span_signed = goal_weight - start
        # Only meaningful when the goal lies in the direction this goal type moves.
        right_way = span_signed < 0 if goal in LOSS_GOALS else span_signed > 0
        if right_way:
            span = round(abs(span_signed), 1)
            moved = (weight_now - start) / span_signed       # 1.0 = at goal
            pct = int(round(max(0.0, min(1.0, moved)) * 100))
            done = round(max(0.0, min(span, moved * span)), 1)

    return {
        "series": series,
        "first": first, "previous": previous,
        "has_distinct_first": first["date"] != previous["date"],
        "weight_now": weight_now,
        "total_change": total_change, "total_days": total_days,
        "last_change": last_change, "last_days": last_days,
        "pace": pace, "expected_pace": expected,
        "goal_weight": goal_weight, "pct_to_goal": pct,
        "done_lbs": done, "span_lbs": span,
        "show_chart": len(series) >= MIN_CHART_POINTS,
    }
