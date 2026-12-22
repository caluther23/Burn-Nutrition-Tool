"""Verify the refactor preserves the original math exactly."""
import itertools
import sys
sys.path.insert(0, '/home/claude/app')

from nutrition_core import (
    calculate_bmr_mifflin, get_tdee_multiplier, calculate_target_calories,
    calculate_protein, fat_pct_from_slider, split_fat_and_carbs,
    estimate_timeframe, ACTIVITY_MULTIPLIERS, GOALS, FAT_LOSS_INTENSITIES,
)

# ---------- ORIGINAL implementations, verbatim ----------
def orig_bmr(age, weight_lbs, hf, hi, gender):
    wk = weight_lbs / 2.20462
    hc = (hf * 30.48) + (hi * 2.54)
    if gender == "Male":
        b = (10*wk) + (6.25*hc) - (5*age) + 5
    else:
        b = (10*wk) + (6.25*hc) - (5*age) - 161
    return round(b, 1)

def orig_goal_adj(goal):
    return {"Fat Loss": -0.20, "Muscle Gain": 0.10, "Body Recomposition": -0.05,
            "Maintenance": 0.0, "Reverse Diet": 0.05}.get(goal, 0.0)

def orig_target_cal(tdee, goal, flt):
    if goal == "Fat Loss":
        if flt == "Low": return round(tdee*0.90)
        elif flt == "Moderate": return round(tdee*0.85)
        else: return round(tdee*0.80)
    return round(tdee * (1 + orig_goal_adj(goal)))

def orig_protein(goal, cw, gw):
    if goal == "Fat Loss": return round(round(gw*1.1, 1))
    elif goal in ["Muscle Gain", "Reverse Diet"]: return round(round(cw*0.9, 1))
    else: return round(round(cw*1.0, 1))

def orig_display_macros(target_calories, protein_g, balance):
    """Original DISPLAY path (the slider path that actually drove output)."""
    protein_cal = protein_g * 4
    remaining_cal = target_calories - protein_cal
    fat_pct = 0.40 - (balance/100)*0.15
    fat_g = round((target_calories*fat_pct)/9, 1)
    fat_cal = fat_g*9
    carb_g = round((remaining_cal - fat_cal)/4, 1)
    return fat_g, carb_g

def orig_timeframe(cw, gw, goal):
    d = abs(cw - gw)
    if goal == "Fat Loss": w = d/0.75
    elif goal == "Muscle Gain": w = d/0.4
    else: return None
    return int(w//4.345), int((w % 4.345)*7), round(w, 1)

# ---------- Sweep ----------
ages = [16, 25, 40, 65, 90]
weights = [110.0, 150.0, 185.5, 240.0, 320.0]
heights = [(4,11),(5,4),(5,10),(6,3),(7,0)]
genders = ["Male", "Female"]
activities = list(ACTIVITY_MULTIPLIERS.keys())

bmr_fail = tdee_fail = cal_fail = prot_fail = tf_fail = 0
n = 0
for age, w, (hf,hi), g in itertools.product(ages, weights, heights, genders):
    a = orig_bmr(age, w, hf, hi, g)
    b = calculate_bmr_mifflin(age, w, hf, hi, g)
    if a != b: bmr_fail += 1
    for act in activities:
        t_o = round(a * {"Sedentary (little to no exercise)":1.2,
            "Lightly Active (light exercise 1-3 days/week)":1.375,
            "Moderately Active (moderate exercise 3-5 days/week)":1.55,
            "Very Active (hard exercise 6-7 days/week)":1.725,
            "Super Active (very hard exercise + physical job)":1.9}[act])
        t_n = round(b * get_tdee_multiplier(act))
        if t_o != t_n: tdee_fail += 1
        for goal in GOALS:
            flts = FAT_LOSS_INTENSITIES if goal == "Fat Loss" else [None]
            for flt in flts:
                c_o = orig_target_cal(t_o, goal, flt)
                c_n, _ = calculate_target_calories(t_n, goal, flt)
                if c_o != c_n: cal_fail += 1
                for gw in [w-30, w+20]:
                    p_o = orig_protein(goal, w, gw)
                    p_n = calculate_protein(goal, w, gw)
                    if p_o != p_n: prot_fail += 1
                    if orig_timeframe(w, gw, goal) != estimate_timeframe(w, gw, goal):
                        tf_fail += 1
                    n += 1

print(f"Combinations tested: {n:,}")
print(f"BMR mismatches:      {bmr_fail}")
print(f"TDEE mismatches:     {tdee_fail}")
print(f"Calorie mismatches:  {cal_fail}")
print(f"Protein mismatches:  {prot_fail}")
print(f"Timeframe mismatch:  {tf_fail}")

# ---------- Slider mapping (INTENTIONALLY CHANGED - item 1) ----------
print("\nFat % of total calories by slider position:")
print(f"{'slider':>7} | {'OLD':>6} | {'NEW':>6}")
for s in [0, 25, 50, 75, 100]:
    old = 0.40 - (s/100)*0.15
    new = fat_pct_from_slider(s)
    print(f"{s:>7} | {old*100:>5.1f}% | {new*100:>5.1f}%")

# Verify carbs still absorb remainder correctly (structure unchanged)
tc, pg = 2000, 165
for s in [0, 50, 100]:
    fo, co = orig_display_macros(tc, pg, s)
    fn, cn = split_fat_and_carbs(tc, pg, fat_pct_from_slider(s))
    print(f"\nslider={s}: OLD fat {fo}g carb {co}g | NEW fat {fn}g carb {cn}g")
    print(f"   NEW macro cal total: {pg*4 + fn*9 + cn*4:.0f} (target {tc})")


# ---------- Display-helper tests (added in deep-dive audit) ----------
def test_display_helpers():
    from nutrition_core import ClientProfile, build_plan
    print("\n=== Display helper checks ===")
    fails = 0

    # per_meal sums back to (near) the daily total
    p = ClientProfile(primary_goal="Fat Loss", fat_loss_type="Moderate",
                      weight_lbs=180.0, goal_weight_lbs=160.0)
    plan = build_plan(p, 50)
    for meals in (3, 4, 5):
        pm = plan.per_meal(meals)
        if pm["protein_g"] * meals > plan.protein_g + meals or pm["protein_g"] < 0:
            fails += 1
    print(f"per_meal split: {'OK' if fails == 0 else 'FAIL'}")

    # has_valid_macros catches negative carbs
    neg = ClientProfile(gender="Female", age=60, weight_lbs=250.0, feet=4, inches=10,
                        goal_weight_lbs=245.0, primary_goal="Fat Loss",
                        fat_loss_type="Aggressive",
                        activity_level="Sedentary (little to no exercise)")
    negplan = build_plan(neg, 0)
    ok = (not negplan.has_valid_macros) and negplan.carb_g < 0
    print(f"has_valid_macros flags negative carbs: {'OK' if ok else 'FAIL'}")
    if not ok:
        fails += 1

    # macro_percentages returns zeros (not negatives) when invalid
    mp = negplan.macro_percentages()
    ok2 = all(v == 0.0 for v in mp.values())
    print(f"macro_percentages zeroed when invalid: {'OK' if ok2 else 'FAIL'}")
    if not ok2:
        fails += 1

    # food anchors never negative
    valid_plan = build_plan(p, 50)
    anchors = valid_plan.food_anchors()
    ok3 = all(not line.strip().startswith("-") for col in anchors.values() for line in col)
    print(f"food anchors non-negative: {'OK' if ok3 else 'FAIL'}")
    if not ok3:
        fails += 1

    print(f"\nDisplay helper failures: {fails}")
    return fails


if __name__ == "__main__" or True:
    test_display_helpers()


def test_tier2_features():
    """Coverage for hydration, fiber, sample day, and batch mode."""
    from nutrition_core import ClientProfile, build_plan
    print("\n=== Tier 2 feature checks ===")
    fails = 0

    p = ClientProfile(weight_lbs=168.0, goal_weight_lbs=145.0,
                      primary_goal="Fat Loss", fat_loss_type="Moderate")
    plan = build_plan(p, 50)

    # Hydration scales with weight; fiber with calories
    if not (plan.water_oz > 0 and plan.fiber_g > 0):
        fails += 1
    print(f"hydration/fiber positive: {'OK' if plan.water_oz>0 and plan.fiber_g>0 else 'FAIL'}")

    # Very active gets a water bump
    pv = ClientProfile(weight_lbs=168.0, goal_weight_lbs=145.0, primary_goal="Fat Loss",
                       fat_loss_type="Moderate",
                       activity_level="Very Active (hard exercise 6-7 days/week)")
    planv = build_plan(pv, 50)
    bump_ok = planv.water_oz > plan.water_oz
    print(f"very-active water bump: {'OK' if bump_ok else 'FAIL'}")
    if not bump_ok:
        fails += 1

    # Sample day totals reconcile to daily targets (within rounding)
    day = plan.sample_day(4)
    tot_cal = sum(m["calories"] for m in day)
    recon = abs(tot_cal - plan.target_calories) <= len(day)
    print(f"sample day reconciles: {'OK' if recon else 'FAIL'} ({tot_cal} vs {plan.target_calories})")
    if not recon:
        fails += 1

    # Sample day empty when macros invalid
    neg = ClientProfile(gender="Female", age=60, weight_lbs=250.0, feet=4, inches=10,
                        goal_weight_lbs=245.0, primary_goal="Fat Loss",
                        fat_loss_type="Aggressive",
                        activity_level="Sedentary (little to no exercise)")
    empty_ok = build_plan(neg, 0).sample_day(4) == []
    print(f"sample day empty when invalid: {'OK' if empty_ok else 'FAIL'}")
    if not empty_ok:
        fails += 1

    # Batch mode processes a small CSV
    from batch import process_csv
    csv = ("name,weight,goal_weight,goal,intensity\n"
           "Alice,150,140,Fat Loss,Low\nBob,200,215,Muscle Gain,")
    zb, res = process_csv(csv.encode())
    batch_ok = sum(1 for r in res if r["status"] == "ok") == 2 and len(zb) > 0
    print(f"batch mode 2 clients: {'OK' if batch_ok else 'FAIL'}")
    if not batch_ok:
        fails += 1

    print(f"\nTier 2 failures: {fails}")
    return fails


test_tier2_features()


def test_life_stage_and_override():
    """Pregnancy, nursing, protein override and the saved client file."""
    import itertools
    import json
    from nutrition_core import (
        ACTIVITY_MULTIPLIERS, FAT_LOSS_INTENSITIES, GOALS, GAIN_GOALS,
        ClientProfile, build_plan, validate_profile, life_stage_gate,
        calculate_bmr_mifflin, calculate_target_calories, bmi_category,
        gestational_gain_range, minimum_protein_g,
        PREGNANCY_CALORIE_ADD, LACTATION_CALORIE_ADD, NURSING_MIN_CALORIES,
    )
    from client_file import build_client_file, parse_client_file, previous_snapshot

    print("\n=== Life stage, override and client file checks ===")
    fails = 0

    def report(label, bad, total=None):
        nonlocal fails
        fails += bad
        extra = f" ({total:,} cases)" if total else ""
        print(f"{label}: {'OK' if bad == 0 else f'FAIL x{bad}'}{extra}")

    weights = [100.0, 135.0, 168.0, 216.0, 300.0]
    heights = [(4, 11), (5, 5), (6, 5)]
    acts = list(ACTIVITY_MULTIPLIERS)

    # 1. Switched off, the new layers change nothing.
    bad = n = 0
    for goal, w, (f, i), act in itertools.product(GOALS, weights, heights, acts):
        for flt in (FAT_LOSS_INTENSITIES if goal == "Fat Loss" else [None]):
            gw = w - 20 if goal == "Fat Loss" else w + 15 if goal in GAIN_GOALS else w
            p = ClientProfile(gender="Female", weight_lbs=w, feet=f, inches=i,
                              goal_weight_lbs=gw, activity_level=act,
                              primary_goal=goal, fat_loss_type=flt)
            plan = build_plan(p, 50)
            expected, _ = calculate_target_calories(plan.tdee, goal, flt)
            n += 1
            if (plan.target_calories != expected or plan.life_stage_add != 0
                    or plan.floor_applied or plan.protein_overridden
                    or plan.daily_calorie_delta != expected - plan.tdee):
                bad += 1
    report("no life stage / no override leaves the plan untouched", bad, n)

    # 2. Pregnancy: maintenance on pre-pregnancy weight + the trimester amount.
    bad = n = 0
    for tri, w, (f, i), act, goal in itertools.product(
            (1, 2, 3), weights, heights, acts, ("Maintenance", "Fat Loss", "Muscle Gain")):
        pre = w - 12
        p = ClientProfile(gender="Female", age=31, weight_lbs=w, feet=f, inches=i,
                          goal_weight_lbs=w - 30, activity_level=act, primary_goal=goal,
                          fat_loss_type="Aggressive", life_stage="Pregnant", trimester=tri,
                          pre_pregnancy_weight_lbs=pre, provider_cleared=True)
        plan = build_plan(p, 50)
        tdee = round(calculate_bmr_mifflin(31, pre, f, i, "Female") * ACTIVITY_MULTIPLIERS[act])
        n += 1
        if (plan.target_calories != tdee + PREGNANCY_CALORIE_ADD[tri]
                or plan.target_calories < plan.tdee      # never a deficit
                or plan.timeframe is not None
                or plan.daily_calorie_delta != 0):
            bad += 1
    report("pregnancy = maintenance + 0/340/450, never a deficit", bad, n)

    # 3. Nursing: goal math first, +500 after, 1,800 floor.
    bad = n = floored = 0
    for goal, w, (f, i), act in itertools.product(GOALS, weights, heights, acts):
        for flt in (FAT_LOSS_INTENSITIES if goal == "Fat Loss" else [None]):
            gw = w - 20 if goal == "Fat Loss" else w + 15 if goal in GAIN_GOALS else w
            p = ClientProfile(gender="Female", weight_lbs=w, feet=f, inches=i,
                              goal_weight_lbs=gw, activity_level=act, primary_goal=goal,
                              fat_loss_type=flt, life_stage="Nursing", provider_cleared=True)
            plan = build_plan(p, 50)
            goal_cal, _ = calculate_target_calories(plan.tdee, goal, flt)
            expected = max(NURSING_MIN_CALORIES, goal_cal + LACTATION_CALORIE_ADD)
            n += 1
            floored += plan.floor_applied
            if (plan.target_calories != expected
                    or plan.floor_applied != (goal_cal + LACTATION_CALORIE_ADD < NURSING_MIN_CALORIES)
                    or plan.target_calories < NURSING_MIN_CALORIES):
                bad += 1
    report(f"nursing = goal calories + 500, floor 1,800 ({floored} floored)", bad, n)

    # 4. Male clients: life stage is ignored entirely.
    a = build_plan(ClientProfile(gender="Male"), 50)
    b = build_plan(ClientProfile(gender="Male", life_stage="Pregnant", trimester=3,
                                 provider_cleared=True), 50)
    report("life stage ignored for male clients",
           int((a.target_calories, a.protein_g, a.fat_g, a.carb_g)
               != (b.target_calories, b.protein_g, b.fat_g, b.carb_g) or b.life_stage != "None"))

    # 5. Gates and blocking validation.
    base = dict(gender="Female", weight_lbs=160.0, goal_weight_lbs=160.0,
                primary_goal="Maintenance", fat_loss_type=None)
    checks = [
        life_stage_gate(ClientProfile(**base, life_stage="Pregnant", provider_cleared=True)) is not None,
        life_stage_gate(ClientProfile(**base, life_stage="Pregnant", trimester=2)) is not None,
        life_stage_gate(ClientProfile(**base, life_stage="Nursing")) is not None,
        life_stage_gate(ClientProfile(**base, life_stage="Nursing", provider_cleared=True)) is None,
        life_stage_gate(ClientProfile(**base)) is None,
        bool(validate_profile(ClientProfile(**{**base, "primary_goal": "Fat Loss",
                                               "fat_loss_type": "Low", "goal_weight_lbs": 150.0},
                                            life_stage="Pregnant", trimester=2,
                                            provider_cleared=True))),
        validate_profile(ClientProfile(**base, life_stage="Pregnant", trimester=2,
                                       provider_cleared=True)) == [],
    ]
    report("clearance / trimester gates and pregnancy goal lock", checks.count(False))

    # 6. BMI categories and weight-gain ranges at their boundaries.
    expected = {18.4: (28, 40), 18.5: (25, 35), 24.9: (25, 35), 25.0: (15, 25),
                29.9: (15, 25), 30.0: (11, 20), 41.0: (11, 20)}
    report("BMI boundaries -> recommended gain ranges",
           sum(gestational_gain_range(bmi) != rng for bmi, rng in expected.items())
           + int(bmi_category(22.0) != "Normal weight"))

    # 7. Protein override: calories never move; the two hand-built reports reproduce.
    bad = n = 0
    for goal, w, override, bal in itertools.product(
            GOALS, weights, (60, 110, 150, 190, 240), (0, 50, 100)):
        gw = w - 20 if goal == "Fat Loss" else w + 15 if goal in GAIN_GOALS else w
        p = ClientProfile(weight_lbs=w, goal_weight_lbs=gw, primary_goal=goal,
                          fat_loss_type="Moderate" if goal == "Fat Loss" else None,
                          protein_override_g=override)
        plan = build_plan(p, bal)
        n += 1
        if plan.protein_g != override or abs(plan.macro_calorie_total - plan.target_calories) > 3:
            bad += 1
        if plan.protein_overridden != (override != plan.formula_protein_g):
            bad += 1
    report("override keeps total calories fixed (within rounding)", bad, n)

    mod = "Moderately Active (moderate exercise 3-5 days/week)"
    s = build_plan(ClientProfile(age=59, gender="Female", feet=5, inches=7, weight_lbs=216.0,
                                 goal_weight_lbs=190.0, activity_level=mod,
                                 protein_override_g=165), 50)
    k = build_plan(ClientProfile(age=39, gender="Female", feet=6, inches=5, weight_lbs=228.3,
                                 goal_weight_lbs=228.3, activity_level=mod,
                                 primary_goal="Body Recomposition", fat_loss_type=None,
                                 protein_override_g=180), 50)
    report("override reproduces the two hand-adjusted reports exactly",
           int((s.target_calories, s.protein_g, s.fat_g, s.carb_g) != (2091, 165, 79.5, 178.9))
           + int((k.target_calories, k.protein_g, k.fat_g, k.carb_g) != (2801, 180, 104.1, 286.1)))

    nursing = ClientProfile(**base, life_stage="Nursing", provider_cleared=True)
    low = ClientProfile(**base, life_stage="Nursing", provider_cleared=True,
                        protein_override_g=minimum_protein_g(nursing) - 1)
    ok_ = ClientProfile(**base, life_stage="Nursing", provider_cleared=True,
                        protein_override_g=minimum_protein_g(nursing))
    report("override cannot go below the pregnancy / nursing protein minimum",
           int(not validate_profile(low)) + int(bool(validate_profile(ok_))))

    # 8. Saved client file.
    p = ClientProfile(client_name="Test Client", gender="Female", weight_lbs=168.0,
                      goal_weight_lbs=145.0, plan_date="2026-12-21", life_stage="Nursing",
                      provider_cleared=True, protein_override_g=140, fat_carb_balance=70)
    plan = build_plan(p, 70)
    earlier = [{"date": "2026-11-30", "weight_lbs": 172.4, "target_calories": 2448},
               {"date": "bad", "weight_lbs": 1}, "junk"]
    saved = json.loads(json.dumps(build_client_file(p, plan, earlier)))
    loaded, history = parse_client_file(saved)
    legacy, legacy_history = parse_client_file({"client_name": "Old", "weight_lbs": 200.0,
                                                "goal_weight_lbs": 180.0,
                                                "primary_goal": "Fat Loss"})
    problems = [
        loaded != p,
        [e["date"] for e in history] != ["2026-11-30", "2026-12-21"],
        len(build_client_file(p, plan, history)["history"]) != 2,     # same-day re-save
        previous_snapshot(history, "2026-12-21")["date"] != "2026-11-30",
        legacy.client_name != "Old" or legacy_history != [],
    ]
    try:
        parse_client_file(["not", "a", "client"])
        problems.append(True)
    except ValueError:
        pass
    report("client file: round trip, history merge, legacy format, bad input", sum(problems))

    print(f"\nLife stage / override failures: {fails}")
    return fails


test_life_stage_and_override()


def test_progress_tracking():
    """Progress over time: totals, pace, percent to goal, chart rules, PDF.

    Everything here is display only. The last check confirms that loading a
    history never changes a single number in the plan itself.
    """
    import datetime
    import random

    try:
        import pymupdf            # only needed to read text back out of the PDF
    except ImportError:
        pymupdf = None

    from client_file import (
        MIN_CHART_POINTS, expected_weekly_pace, plan_snapshot, progress_summary,
        weight_series,
    )
    from nutrition_core import ClientProfile, build_plan
    from pdf_report import generate_pdf

    print("\n=== Progress tracking ===")
    fails = 0

    def report(label, bad, total=None):
        nonlocal fails
        fails += bad
        suffix = f" ({total} cases)" if total else ""
        print(f"{label}: {'OK' if bad == 0 else f'FAIL x{bad}'}{suffix}")

    def snap(date, weight, goal="Fat Loss", **extra):
        return {"date": date, "weight_lbs": weight, "target_calories": 1900,
                "primary_goal": goal, **extra}

    history = [snap("2026-09-01", 216.0), snap("2026-10-15", 210.0), snap("2026-12-08", 205.0)]
    now = {"date": "2026-12-22", "weight_lbs": 203.5, "primary_goal": "Fat Loss",
           "goal_weight_lbs": 191.0, "life_stage": "None"}

    # 1. Known case, worked by hand.
    s = progress_summary(history, now)
    report("totals, pace and percent to goal match a hand-worked case", sum([
        s["total_change"] != -12.5, s["total_days"] != 112,
        s["last_change"] != -1.5, s["last_days"] != 14,
        s["pace"] != -0.75, s["expected_pace"] != -0.75,
        s["pct_to_goal"] != 50, s["done_lbs"] != 12.5, s["span_lbs"] != 25.0,
        not s["show_chart"], not s["has_distinct_first"],
        [p["weight_lbs"] for p in s["series"]] != [216.0, 210.0, 205.0, 203.5],
    ]))

    # 2. What counts as an earlier plan.
    same_day = history + [snap("2026-12-22", 999.0)]
    later = history + [snap("2027-02-01", 150.0)]
    report("no earlier plan -> nothing to compare; same-day and future plans ignored", sum([
        progress_summary([], now) is not None,
        progress_summary(None, now) is not None,
        progress_summary([snap("2026-12-22", 210.0)], now) is not None,
        weight_series(same_day, now) != weight_series(history, now),
        weight_series(later, now) != weight_series(history, now),
        progress_summary(["junk", {"date": "bad"}], now) is not None,
    ]))

    # 3. Chart needs three weigh-ins; pace needs a week.
    report("chart appears at three points, pace after seven days", sum([
        progress_summary(history[-1:], now)["show_chart"],
        not progress_summary(history[-2:], now)["show_chart"],
        MIN_CHART_POINTS != 3,
        progress_summary([snap("2026-12-16", 204.0)], now)["pace"] is not None,   # 6 days
        progress_summary([snap("2026-12-15", 204.5)], now)["pace"] != -1.0,       # 7 days
    ]))

    # 4. Expected pace comes from the plan that was being followed.
    report("expected pace by goal uses the timeframe rates", sum([
        expected_weekly_pace(snap("2026-01-01", 200, "Fat Loss")) != -0.75,
        expected_weekly_pace(snap("2026-01-01", 200, "Muscle Gain")) != 0.40,
        expected_weekly_pace(snap("2026-01-01", 200, "Maintenance")) != 0.0,
        expected_weekly_pace(snap("2026-01-01", 200, "Body Recomposition")) != 0.0,
        expected_weekly_pace(snap("2026-01-01", 200, "Reverse Diet")) is not None,
        expected_weekly_pace(snap("2026-01-01", 200, "Maintenance", life_stage="Pregnant")) is not None,
        expected_weekly_pace(snap("2026-01-01", 200, "Fat Loss", floor_applied=True)) is not None,
        expected_weekly_pace(None) is not None,
    ]))

    # 5. Percent to goal: clamped, direction-aware, absent where it has no meaning.
    def pct(weight, goal_weight, goal="Fat Loss", life_stage="None", start=200.0):
        cur = {"date": "2026-12-22", "weight_lbs": weight, "primary_goal": goal,
               "goal_weight_lbs": goal_weight, "life_stage": life_stage}
        return progress_summary([snap("2026-10-01", start, goal)], cur)["pct_to_goal"]

    report("percent to goal is clamped and only shown where it means something", sum([
        pct(190, 180) != 50, pct(180, 180) != 100, pct(170, 180) != 100,
        pct(205, 180) != 0,                               # moved the wrong way
        pct(205, 210, "Muscle Gain") != 50,
        pct(200, 200) is not None,                        # already at goal at the start
        pct(190, 210) is not None,                        # fat-loss goal above the start
        pct(190, 180, "Maintenance") is not None,
        pct(190, 180, "Maintenance", "Pregnant") is not None,
    ]))
    preg_now = {**now, "life_stage": "Pregnant", "primary_goal": "Maintenance"}
    s_preg = progress_summary(history, preg_now)
    report("pregnancy: no pace, no pace expectation, no percent to goal",
           int(s_preg["pace"] is not None) + int(s_preg["expected_pace"] is not None)
           + int(s_preg["pct_to_goal"] is not None))

    # 6. Randomised invariants.
    rng = random.Random(7)
    bad = n = 0
    start_day = datetime.date(2025, 1, 1)
    for _ in range(3000):
        count = rng.randint(1, 30)
        days = sorted(rng.sample(range(0, 700), count))
        hist = [snap((start_day + datetime.timedelta(days=d)).isoformat(),
                     round(rng.uniform(100, 320), 1),
                     rng.choice(["Fat Loss", "Muscle Gain", "Maintenance",
                                 "Body Recomposition", "Reverse Diet"])) for d in days]
        rng.shuffle(hist)
        goal = rng.choice(["Fat Loss", "Muscle Gain", "Maintenance", "Reverse Diet"])
        cur = {"date": (start_day + datetime.timedelta(days=701)).isoformat(),
               "weight_lbs": round(rng.uniform(100, 320), 1), "primary_goal": goal,
               "goal_weight_lbs": round(rng.uniform(100, 320), 1), "life_stage": "None"}
        r = progress_summary(hist, cur)
        dates = [p["date"] for p in r["series"]]
        n += 1
        bad += any([
            dates != sorted(dates) or len(set(dates)) != len(dates),
            len(r["series"]) != count + 1,
            r["series"][-1]["weight_lbs"] != cur["weight_lbs"],
            abs(r["total_change"] - (cur["weight_lbs"] - r["series"][0]["weight_lbs"])) > 0.051,
            abs(r["last_change"] - (cur["weight_lbs"] - r["series"][-2]["weight_lbs"])) > 0.051,
            r["pct_to_goal"] is not None and not 0 <= r["pct_to_goal"] <= 100,
            r["done_lbs"] is not None and not 0 <= r["done_lbs"] <= r["span_lbs"],
            r["show_chart"] != (count + 1 >= 3),
        ])
    report("series order, totals and bounds hold for random histories", bad, n)

    # 7. The report builds for every history length, and history never touches the plan.
    mod = "Moderately Active (moderate exercise 3-5 days/week)"
    profile = ClientProfile(client_name="Test Client", gender="Female", weight_lbs=160.5,
                            goal_weight_lbs=145.0, activity_level=mod, plan_date="2026-12-22")
    plan = build_plan(profile, 50)
    before = plan_snapshot(profile, plan)
    bad = n = 0
    def pdf_text(data):
        if pymupdf is None:
            return None
        return "".join(page.get_text() for page in pymupdf.open(stream=data, filetype="pdf"))

    for count in list(range(0, 13)) + [30, 60]:
        hist = [snap((datetime.date(2026, 12, 22) - datetime.timedelta(days=7 * (count - i))).isoformat(),
                     175.0 - i * 0.4) for i in range(count)]
        data = generate_pdf(profile, plan, history=hist).getvalue()
        text = pdf_text(data)
        n += 1
        bad += not data.startswith(b"%PDF")
        if text is not None:
            bad += ("Your Progress" in text) != (count >= 2)      # earlier plans + today >= 3
            bad += ("Since Last Plan" in text) != (count >= 1)
            bad += ("Since You Started" in text) != (count >= 2)
        bad += plan_snapshot(profile, build_plan(profile, 50)) != before
    preg = ClientProfile(client_name="Test Client", gender="Female", weight_lbs=168.0,
                         goal_weight_lbs=168.0, activity_level=mod, plan_date="2026-12-22",
                         primary_goal="Maintenance", fat_loss_type=None, life_stage="Pregnant",
                         trimester=2, provider_cleared=True)
    text = pdf_text(generate_pdf(preg, build_plan(preg, 50), history=history).getvalue())
    bad += text is not None and "Your Progress" in text
    n += 1
    if pymupdf is None:
        print("(pymupdf not installed: PDF text checks skipped, build checks still run)")
    report("PDF shows the chart only with three weigh-ins, never in pregnancy; plan untouched",
           bad, n)

    print(f"\nProgress tracking failures: {fails}")
    return fails


test_progress_tracking()
