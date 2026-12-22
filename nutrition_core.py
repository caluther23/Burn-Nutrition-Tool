"""
nutrition_core.py
-----------------
Pure calculation layer for the Burn Boot Camp Client Nutrition Report.

Contains NO Streamlit code so it can be unit-tested, reused, or swapped into
another front end. All original formulas are preserved exactly as authored;
pregnancy / nursing adjustments and the protein override are layered on top
and do nothing unless they are switched on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict, field
from typing import Optional

# ============================================================
#  CONSTANTS
# ============================================================

LBS_PER_KG = 2.20462
CM_PER_FOOT = 30.48
CM_PER_INCH = 2.54

CAL_PER_G_PROTEIN = 4
CAL_PER_G_CARB = 4
CAL_PER_G_FAT = 9

WEEKS_PER_MONTH = 4.345

# Threshold below which a low-carb warning is surfaced (item #4)
LOW_CARB_WARNING_THRESHOLD_G = 50

# ---- Hydration & fiber guidance (educational reference; NOT part of the
# calorie or macro formulas) ----
# Baseline water: ~0.5 fl oz per lb of bodyweight is a common practical guideline.
# A training bump adds a modest allowance for active clients.
WATER_OZ_PER_LB = 0.5
WATER_TRAINING_BUMP_OZ = 16  # extra allowance for very/super active
OZ_PER_CUP = 8

# Fiber: dietary guidance is ~14 g per 1,000 kcal.
FIBER_G_PER_1000_KCAL = 14

ACTIVITY_MULTIPLIERS = {
    "Sedentary (little to no exercise)": 1.2,
    "Lightly Active (light exercise 1-3 days/week)": 1.375,
    "Moderately Active (moderate exercise 3-5 days/week)": 1.55,
    "Very Active (hard exercise 6-7 days/week)": 1.725,
    "Super Active (very hard exercise + physical job)": 1.9,
}
DEFAULT_ACTIVITY_MULTIPLIER = 1.55

GOAL_ADJUSTMENTS = {
    "Fat Loss": -0.20,
    "Muscle Gain": 0.10,
    "Body Recomposition": -0.05,
    "Maintenance": 0.0,
    "Reverse Diet": 0.05,
}

FAT_LOSS_TDEE_FACTORS = {
    "Low": 0.90,
    "Moderate": 0.85,
    "Aggressive": 0.80,
}

# Protein multipliers by goal. Fat Loss anchors on GOAL weight; others on CURRENT weight.
PROTEIN_RULES = {
    "Fat Loss": ("goal", 1.1),
    "Muscle Gain": ("current", 0.9),
    "Reverse Diet": ("current", 0.9),
    "Body Recomposition": ("current", 1.0),
    "Maintenance": ("current", 1.0),
}
DEFAULT_PROTEIN_RULE = ("current", 1.0)

# Fat as a percentage of TOTAL calories.
# Baseline (slider centered) = 0.30, matching the documented baseline macro split.
# Slider 0 (all Fat) -> 0.40 ; slider 100 (all Carbs) -> 0.20 ; slider 50 -> 0.30
BASELINE_FAT_PCT = 0.30
FAT_PCT_SWING = 0.10  # +/- around baseline

# Weekly rate of change assumptions for goal timeframe estimates (lbs/week)
TIMEFRAME_RATES = {
    "Fat Loss": 0.75,
    "Muscle Gain": 0.40,
}

GOALS = ["Fat Loss", "Muscle Gain", "Body Recomposition", "Maintenance", "Reverse Diet"]
FAT_LOSS_INTENSITIES = ["Low", "Moderate", "Aggressive"]
GENDERS = ["Male", "Female"]

# Goals that require goal weight > current weight
GAIN_GOALS = {"Muscle Gain", "Reverse Diet"}
LOSS_GOALS = {"Fat Loss"}

# ============================================================
#  LIFE STAGE: PREGNANCY & NURSING  (clinical reference values)
# ============================================================
# These are ADDITIVE daily calorie amounts, not percentages: the energy cost of
# a pregnancy or of milk production does not scale with the mother's body size.
#
# Sources: Dietary Reference Intakes (National Academies) as published by the
# Academy of Nutrition and Dietetics, NIH/NICHD, and CDC; weight-gain ranges
# are the Institute of Medicine (2009) guidelines used by ACOG and CDC.
LIFE_STAGE_NONE = "None"
LIFE_STAGE_PREGNANT = "Pregnant"
LIFE_STAGE_NURSING = "Nursing"
LIFE_STAGES = [LIFE_STAGE_NONE, LIFE_STAGE_PREGNANT, LIFE_STAGE_NURSING]

# Extra calories per day by trimester (single baby).
PREGNANCY_CALORIE_ADD = {1: 0, 2: 340, 3: 450}
TRIMESTER_LABELS = {1: "1st", 2: "2nd", 3: "3rd"}

# During pregnancy the plan is always maintenance + the trimester increase.
# Deficits and surpluses beyond that are not generated.
PREGNANCY_GOAL = "Maintenance"

# Extra calories per day while exclusively breastfeeding (gross cost of milk
# production). Added AFTER the goal adjustment so a deficit never discounts it.
LACTATION_CALORIE_ADD = 500

# Eating below roughly 1,500-1,800 kcal/day can put milk supply at risk; the
# target is held at the high end of that range.
NURSING_MIN_CALORIES = 1800
NURSING_MAX_LOSS_LBS_PER_WEEK = 1.5

# Recommended total pregnancy weight gain (lbs, single baby) by PRE-pregnancy BMI.
BMI_UNDERWEIGHT = "Underweight"
BMI_NORMAL = "Normal weight"
BMI_OVERWEIGHT = "Overweight"
BMI_OBESE = "Obese"
GESTATIONAL_GAIN_RANGES = {
    BMI_UNDERWEIGHT: (28, 40),
    BMI_NORMAL: (25, 35),
    BMI_OVERWEIGHT: (15, 25),
    BMI_OBESE: (11, 20),
}

# Protein RDA while pregnant / nursing (g per kg per day). A protein override
# is not allowed to go below these.
PREGNANCY_PROTEIN_RDA_G_PER_KG = 1.1
LACTATION_PROTEIN_RDA_G_PER_KG = 1.3

# Extra water (fl oz/day) reflecting the rise in adequate intake for total
# water: +0.3 L in pregnancy, +1.1 L while nursing.
WATER_PREGNANCY_BUMP_OZ = 10
WATER_NURSING_BUMP_OZ = 32

# ---- Protein override (trainer-set protein target) ----
PROTEIN_OVERRIDE_MIN_G = 30
PROTEIN_OVERRIDE_MAX_G = 600
# Below this, a non-blocking warning asks the trainer to confirm.
PROTEIN_OVERRIDE_WARN_G_PER_LB = 0.7


# ============================================================
#  UNIT CONVERSION
# ============================================================

def lbs_to_kg(weight_lbs: float) -> float:
    return weight_lbs / LBS_PER_KG


def feet_inches_to_cm(feet: int, inches: int) -> float:
    return (feet * CM_PER_FOOT) + (inches * CM_PER_INCH)


# ============================================================
#  CORE FORMULAS  (unchanged from original)
# ============================================================

def calculate_bmr_mifflin(age: int, weight_lbs: float, height_feet: int,
                          height_inches: int, gender: str) -> float:
    """Mifflin-St Jeor basal metabolic rate."""
    weight_kg = lbs_to_kg(weight_lbs)
    height_cm = feet_inches_to_cm(height_feet, height_inches)

    bmr = (10 * weight_kg) + (6.25 * height_cm) - (5 * age)
    bmr += 5 if gender == "Male" else -161
    return round(bmr, 1)


def get_tdee_multiplier(activity: str) -> float:
    return ACTIVITY_MULTIPLIERS.get(activity, DEFAULT_ACTIVITY_MULTIPLIER)


def get_goal_adjustment(goal: str) -> float:
    return GOAL_ADJUSTMENTS.get(goal, 0.0)


def calculate_target_calories(tdee: int, goal: str,
                              fat_loss_intensity: Optional[str] = None) -> tuple[int, float]:
    """
    Returns (target_calories, effective_adjustment_fraction).

    Fat Loss uses the intensity-specific TDEE factor. The returned adjustment is
    DERIVED from that factor so display text can never drift from the math.
    """
    if goal == "Fat Loss":
        factor = FAT_LOSS_TDEE_FACTORS.get(
            fat_loss_intensity, FAT_LOSS_TDEE_FACTORS["Moderate"]
        )
        return round(tdee * factor), factor - 1.0

    adjustment = get_goal_adjustment(goal)
    return round(tdee * (1 + adjustment)), adjustment


def calculate_protein(goal: str, current_weight_lbs: float,
                      goal_weight_lbs: float) -> int:
    """Protein target in grams, anchored per the goal's rule."""
    anchor, multiplier = PROTEIN_RULES.get(goal, DEFAULT_PROTEIN_RULE)
    weight = goal_weight_lbs if anchor == "goal" else current_weight_lbs
    return round(weight * multiplier)


def fat_pct_from_slider(balance: int) -> float:
    """
    Map the 0-100 Fat<->Carb slider onto a fat percentage of total calories.

    balance=0   -> 0.40 (higher fat)
    balance=50  -> 0.30 (baseline)
    balance=100 -> 0.20 (higher carb)
    """
    return BASELINE_FAT_PCT + FAT_PCT_SWING * (1 - balance / 50.0)


def split_fat_and_carbs(target_calories: int, protein_g: float,
                        fat_pct: float) -> tuple[float, float]:
    """
    Fat is a percentage of TOTAL calories (unchanged behavior).
    Carbs absorb the remainder after protein and fat.
    """
    protein_cal = protein_g * CAL_PER_G_PROTEIN
    remaining_cal = target_calories - protein_cal

    fat_g = round((target_calories * fat_pct) / CAL_PER_G_FAT, 1)
    fat_cal = fat_g * CAL_PER_G_FAT
    carb_g = round((remaining_cal - fat_cal) / CAL_PER_G_CARB, 1)

    return fat_g, carb_g


def estimate_timeframe(current_weight: float, goal_weight: float,
                       goal: str) -> Optional[tuple[int, int, float]]:
    """Returns (months, days, total_weeks) or None if goal has no weight target."""
    rate = TIMEFRAME_RATES.get(goal)
    if rate is None:
        return None

    weight_diff = abs(current_weight - goal_weight)
    if weight_diff == 0:
        return 0, 0, 0.0

    weeks = weight_diff / rate
    months = int(weeks // WEEKS_PER_MONTH)
    days = int((weeks % WEEKS_PER_MONTH) * 7)
    return months, days, round(weeks, 1)


def estimate_water_oz(weight_lbs: float, activity: str) -> int:
    """Daily water guideline in fluid ounces (educational; not a macro formula)."""
    base = weight_lbs * WATER_OZ_PER_LB
    if activity in ("Very Active (hard exercise 6-7 days/week)",
                    "Super Active (very hard exercise + physical job)"):
        base += WATER_TRAINING_BUMP_OZ
    return round(base)


def estimate_fiber_g(target_calories: int) -> int:
    """Daily fiber guideline in grams, from ~14 g per 1,000 kcal."""
    return round(target_calories / 1000 * FIBER_G_PER_1000_KCAL)


# ============================================================
#  LIFE STAGE & OVERRIDE HELPERS
# ============================================================

def calculate_bmi(weight_lbs: float, feet: int, inches: int) -> float:
    """Body mass index from pounds and feet/inches."""
    height_m = feet_inches_to_cm(feet, inches) / 100
    if height_m <= 0:
        return 0.0
    return round(lbs_to_kg(weight_lbs) / (height_m ** 2), 1)


def bmi_category(bmi: float) -> str:
    if bmi < 18.5:
        return BMI_UNDERWEIGHT
    if bmi < 25:
        return BMI_NORMAL
    if bmi < 30:
        return BMI_OVERWEIGHT
    return BMI_OBESE


def gestational_gain_range(pre_pregnancy_bmi: float) -> tuple[int, int]:
    """Recommended total pregnancy weight gain (lbs) for a pre-pregnancy BMI."""
    return GESTATIONAL_GAIN_RANGES[bmi_category(pre_pregnancy_bmi)]


def life_stage_calorie_add(life_stage: str, trimester: Optional[int] = None) -> int:
    """Additive daily calories for pregnancy (by trimester) or nursing."""
    if life_stage == LIFE_STAGE_PREGNANT:
        return PREGNANCY_CALORIE_ADD.get(trimester, 0)
    if life_stage == LIFE_STAGE_NURSING:
        return LACTATION_CALORIE_ADD
    return 0


def redistribute_protein_change(formula_protein_g: float, new_protein_g: float,
                                fat_g: float, carb_g: float) -> tuple[float, float]:
    """Move the calories freed (or needed) by a protein change evenly into fat
    and carbohydrate, so total calories stay exactly where they were.

    Example: 209g -> 165g frees 176 kcal; 88 go to fat (+9.8g), 88 to carbs (+22g).
    """
    freed_cal = (formula_protein_g - new_protein_g) * CAL_PER_G_PROTEIN
    half = freed_cal / 2
    new_fat = round(fat_g + half / CAL_PER_G_FAT, 1)
    new_carb = round(carb_g + half / CAL_PER_G_CARB, 1)
    return new_fat, new_carb


# ============================================================
#  FOOD PORTION ANCHORS  (educational reference only)
# ============================================================
# Approximate grams of the target macro per common serving. These translate an
# abstract gram target into recognizable portions. They are display aids and are
# deliberately NOT part of any calorie or macro calculation.

# grams of PROTEIN per listed serving: (singular, plural, grams_per_serving)
_PROTEIN_REF = [
    ("oz cooked chicken breast", "oz cooked chicken breast", 8.0),  # ~8g/oz
    ("large egg", "large eggs", 6.0),                               # ~6g each
    ("cup Greek yogurt", "cups Greek yogurt", 22.0),                # ~22g/cup nonfat
    ("scoop whey protein", "scoops whey protein", 24.0),            # ~24g/scoop
]
# grams of FAT per listed serving
_FAT_REF = [
    ("tbsp olive oil", "tbsp olive oil", 14.0),
    ("oz mixed nuts", "oz mixed nuts", 15.0),
    ("medium avocado", "medium avocados", 22.0),
    ("tbsp nut butter", "tbsp nut butter", 8.0),
]
# grams of CARB per listed serving
_CARB_REF = [
    ("cup cooked rice", "cups cooked rice", 45.0),
    ("medium banana", "medium bananas", 27.0),
    ("slice whole-grain bread", "slices whole-grain bread", 15.0),
    ("cup cooked oats", "cups cooked oats", 27.0),
]


def _anchor_line(target_g: float, singular: str, plural: str, per: float) -> str:
    """Return a friendly portion equivalent, e.g. '~6-7 scoops whey protein'.

    Uses a small range for fractional counts (reads more naturally than a
    decimal) and a clean '~N' for whole-ish counts.
    """
    if per <= 0 or target_g <= 0:
        return f"0 {plural}"

    count = target_g / per

    if count < 1:
        if count <= 0.4:
            return f"about {chr(0xBD)} {singular}"  # ½
        return f"about 1 {singular}"

    low = int(count)
    high = low + 1
    frac = count - low

    if frac < 0.2:
        return f"~{low} {singular if low == 1 else plural}"
    if frac > 0.8:
        return f"~{high} {singular if high == 1 else plural}"

    return f"~{low}-{high} {plural}"


def protein_anchors(protein_g: float) -> list[str]:
    return [_anchor_line(protein_g, s, p, g) for s, p, g in _PROTEIN_REF]


def fat_anchors(fat_g: float) -> list[str]:
    return [_anchor_line(fat_g, s, p, g) for s, p, g in _FAT_REF]


def carb_anchors(carb_g: float) -> list[str]:
    return [_anchor_line(carb_g, s, p, g) for s, p, g in _CARB_REF]


# ============================================================
#  RESULT CONTAINERS
# ============================================================

@dataclass
class ClientProfile:
    """Everything the trainer entered."""
    client_name: str = ""
    age: int = 30
    gender: str = "Male"
    feet: int = 5
    inches: int = 8
    weight_lbs: float = 180.0
    goal_weight_lbs: float = 160.0
    activity_level: str = "Moderately Active (moderate exercise 3-5 days/week)"
    primary_goal: str = "Fat Loss"
    fat_loss_type: Optional[str] = "Moderate"
    client_notes: str = ""
    meals_per_day: int = 3
    # Optional hand-off details (used on the PDF; safe to leave blank)
    review_weeks: int = 3
    plan_date: str = ""  # ISO date string; blank -> today at render time
    # Life stage (only honored for female clients)
    life_stage: str = LIFE_STAGE_NONE
    trimester: Optional[int] = None
    pre_pregnancy_weight_lbs: Optional[float] = None
    provider_cleared: bool = False
    # Fine tuning
    protein_override_g: Optional[int] = None
    fat_carb_balance: int = 50

    def __post_init__(self) -> None:
        """Normalize loosely-typed input (hand-edited JSON, CSV rows)."""
        stage = str(self.life_stage or "").strip().lower()
        self.life_stage = next(
            (s for s in LIFE_STAGES if s.lower() == stage), LIFE_STAGE_NONE
        )

        try:
            tri = int(float(self.trimester)) if self.trimester not in (None, "") else None
        except (TypeError, ValueError):
            tri = None
        self.trimester = tri if tri in PREGNANCY_CALORIE_ADD else None

        try:
            pre = float(self.pre_pregnancy_weight_lbs) if self.pre_pregnancy_weight_lbs else None
        except (TypeError, ValueError):
            pre = None
        self.pre_pregnancy_weight_lbs = pre if pre and pre > 0 else None

        try:
            ov = int(round(float(self.protein_override_g))) if self.protein_override_g else None
        except (TypeError, ValueError):
            ov = None
        self.protein_override_g = ov if ov and ov > 0 else None

        if isinstance(self.provider_cleared, str):
            self.provider_cleared = self.provider_cleared.strip().lower() in (
                "true", "yes", "y", "1", "cleared")
        else:
            self.provider_cleared = bool(self.provider_cleared)

        try:
            self.fat_carb_balance = max(0, min(100, int(self.fat_carb_balance)))
        except (TypeError, ValueError):
            self.fat_carb_balance = 50

    # ---- life stage ----
    @property
    def effective_life_stage(self) -> str:
        """Life stage actually applied: only female clients can be pregnant/nursing."""
        if self.gender != "Female":
            return LIFE_STAGE_NONE
        return self.life_stage

    @property
    def is_pregnant(self) -> bool:
        return self.effective_life_stage == LIFE_STAGE_PREGNANT

    @property
    def is_nursing(self) -> bool:
        return self.effective_life_stage == LIFE_STAGE_NURSING

    @property
    def base_weight_lbs(self) -> float:
        """Weight the energy estimate is built on.

        In pregnancy that is the PRE-pregnancy weight when known, so that fetal
        and fluid weight are not double-counted on top of the trimester
        increase. Otherwise it is the current weight.
        """
        if self.is_pregnant and self.pre_pregnancy_weight_lbs:
            return self.pre_pregnancy_weight_lbs
        return self.weight_lbs

    @property
    def life_stage_display(self) -> str:
        if self.is_pregnant:
            label = TRIMESTER_LABELS.get(self.trimester)
            return f"Pregnant — {label} trimester" if label else "Pregnant"
        if self.is_nursing:
            return "Nursing"
        return ""

    @property
    def height_display(self) -> str:
        return f"{self.feet}'{self.inches}\""

    @property
    def first_name(self) -> str:
        return self.client_name.split()[0] if self.client_name.strip() else "there"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ClientProfile":
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


@dataclass
class NutritionPlan:
    """Everything derived from a ClientProfile."""
    bmr: float
    tdee: int
    target_calories: int
    adjustment: float
    protein_g: int
    fat_g: float
    carb_g: float
    fat_pct: float
    timeframe: Optional[tuple[int, int, float]] = None
    water_oz: int = 0
    fiber_g: int = 0
    warnings: list[str] = field(default_factory=list)
    # ---- life stage ----
    life_stage: str = LIFE_STAGE_NONE
    trimester: Optional[int] = None
    goal_calories: int = 0          # goal-adjusted calories BEFORE the life-stage add
    life_stage_add: int = 0         # additive pregnancy / nursing calories
    floor_applied: bool = False     # nursing minimum raised the target
    unfloored_calories: int = 0     # what the math gave before the floor
    energy_weight_lbs: float = 0.0  # weight the BMR was computed from
    used_pre_pregnancy_weight: bool = False
    pre_pregnancy_bmi: Optional[float] = None
    pre_pregnancy_bmi_category: Optional[str] = None
    gain_range: Optional[tuple[int, int]] = None
    gain_so_far: Optional[float] = None
    # ---- protein override ----
    formula_protein_g: int = 0      # what the standard rule produced
    protein_overridden: bool = False
    protein_anchor_weight_lbs: float = 0.0
    protein_anchor_label: str = "current bodyweight"

    # ---- derived display values ----
    @property
    def maintenance_calories(self) -> int:
        """Her full daily need: TDEE plus any pregnancy / nursing increase."""
        return self.tdee + self.life_stage_add

    @property
    def actual_fat_pct(self) -> float:
        """Fat as a share of total calories after any protein override."""
        if self.target_calories <= 0:
            return 0.0
        return self.fat_cal / self.target_calories

    @property
    def protein_cal(self) -> float:
        return self.protein_g * CAL_PER_G_PROTEIN

    @property
    def fat_cal(self) -> float:
        return self.fat_g * CAL_PER_G_FAT

    @property
    def carb_cal(self) -> float:
        return self.carb_g * CAL_PER_G_CARB

    @property
    def macro_calorie_total(self) -> float:
        return self.protein_cal + self.fat_cal + self.carb_cal

    @property
    def daily_calorie_delta(self) -> int:
        """Signed daily deficit/surplus vs her full daily need.

        With no life stage this is simply target - TDEE (unchanged behavior).
        While pregnant or nursing, the increase is part of what she needs, so
        it is not counted as a surplus.
        """
        return self.target_calories - self.maintenance_calories

    @property
    def adjustment_label(self) -> str:
        if self.adjustment < 0:
            return "deficit"
        if self.adjustment > 0:
            return "surplus"
        return "maintenance"

    @property
    def has_valid_macros(self) -> bool:
        """False when the split produced negative carbs (targets over-constrained).

        A single flag the UI and PDF can check before rendering any macro
        breakdown, so negative values never reach a client-facing surface.
        """
        return self.carb_g >= 0 and self.fat_g >= 0

    def macro_percentages(self) -> dict[str, float]:
        total = self.macro_calorie_total
        if total <= 0 or not self.has_valid_macros:
            return {"Protein": 0.0, "Fat": 0.0, "Carbs": 0.0}
        return {
            "Protein": round(self.protein_cal / total * 100, 1),
            "Fat": round(self.fat_cal / total * 100, 1),
            "Carbs": round(self.carb_cal / total * 100, 1),
        }

    def protein_per_lb(self, weight_lbs: float) -> float:
        return round(self.protein_g / weight_lbs, 2) if weight_lbs else 0.0

    @property
    def water_cups(self) -> int:
        return round(self.water_oz / OZ_PER_CUP) if self.water_oz else 0

    def per_meal(self, meals: int) -> dict[str, float]:
        """Evenly split daily targets across a meal count (display reference only)."""
        meals = max(1, meals)
        return {
            "calories": round(self.target_calories / meals),
            "protein_g": round(self.protein_g / meals),
            "fat_g": round(self.fat_g / meals),
            "carb_g": round(self.carb_g / meals),
        }

    def food_anchors(self) -> dict[str, list[str]]:
        """Plain-language portion equivalents for each macro target.

        Educational reference only — these do not feed back into any calorie or
        macro calculation. Values are rounded to sensible kitchen quantities.
        """
        return {
            "protein": protein_anchors(self.protein_g),
            "fat": fat_anchors(self.fat_g),
            "carb": carb_anchors(self.carb_g),
        }

    def sample_day(self, meals: int) -> list[dict]:
        """Build an illustrative day: split targets across named meals.

        Returns a list of {name, protein_g, fat_g, carb_g, calories, idea}.
        This is a starting-point example, not a prescription, and uses only the
        already-computed macro targets — no new calculation of calories/macros.
        """
        if not self.has_valid_macros:
            return []

        meals = max(1, min(meals, 5))
        names_by_count = {
            1: ["All-day total"],
            2: ["Meal 1", "Meal 2"],
            3: ["Breakfast", "Lunch", "Dinner"],
            4: ["Breakfast", "Lunch", "Snack", "Dinner"],
            5: ["Breakfast", "Snack", "Lunch", "Snack", "Dinner"],
        }
        # Rough, sensible distribution of the day's calories across slots.
        weights_by_count = {
            1: [1.0],
            2: [0.5, 0.5],
            3: [0.3, 0.35, 0.35],
            4: [0.28, 0.32, 0.12, 0.28],
            5: [0.25, 0.1, 0.28, 0.1, 0.27],
        }
        ideas_by_count = {
            3: ["Eggs + oats + fruit",
                "Lean protein + rice + vegetables",
                "Protein + potato/grain + salad"],
            4: ["Eggs + oats + fruit",
                "Lean protein + rice + vegetables",
                "Greek yogurt + nuts",
                "Protein + potato/grain + salad"],
            5: ["Eggs + oats + fruit",
                "Protein shake + banana",
                "Lean protein + rice + vegetables",
                "Greek yogurt + berries",
                "Protein + potato/grain + salad"],
        }
        ideas_by_count[1] = ["Spread your targets across the day"]
        ideas_by_count[2] = ["Protein + carbs + veg", "Protein + carbs + healthy fat"]

        names = names_by_count[meals]
        weights = weights_by_count[meals]
        ideas = ideas_by_count[meals]

        day = []
        for name, w, idea in zip(names, weights, ideas):
            day.append({
                "name": name,
                "protein_g": round(self.protein_g * w),
                "fat_g": round(self.fat_g * w),
                "carb_g": round(self.carb_g * w),
                "calories": round(self.target_calories * w),
                "idea": idea,
            })
        return day


# ============================================================
#  ORCHESTRATION
# ============================================================

def minimum_protein_g(profile: ClientProfile) -> Optional[int]:
    """Lowest protein an override may set while pregnant or nursing (the RDA)."""
    if profile.is_pregnant:
        return math.ceil(lbs_to_kg(profile.base_weight_lbs) * PREGNANCY_PROTEIN_RDA_G_PER_KG)
    if profile.is_nursing:
        return math.ceil(lbs_to_kg(profile.weight_lbs) * LACTATION_PROTEIN_RDA_G_PER_KG)
    return None


def build_plan(profile: ClientProfile, fat_carb_balance: int = 50) -> NutritionPlan:
    """Run the full pipeline for a profile at a given slider position.

    Order of operations:
      1. BMR (Mifflin-St Jeor) -> TDEE                      [unchanged]
      2. Goal adjustment applied to TDEE                    [unchanged]
      3. Pregnancy / nursing calories ADDED on top          [life stage only]
      4. Nursing minimum applied                            [nursing only]
      5. Protein by rule, fat by slider, carbs the rest     [unchanged]
      6. Optional protein override, freed calories split
         evenly between fat and carbs                       [override only]

    With no life stage and no override, steps 3, 4 and 6 do nothing and the
    result is identical to the original calculation.
    """
    stage = profile.effective_life_stage
    pregnant = stage == LIFE_STAGE_PREGNANT
    nursing = stage == LIFE_STAGE_NURSING

    # 1. Energy estimate. In pregnancy this is built on pre-pregnancy weight
    #    when known (see ClientProfile.base_weight_lbs).
    energy_weight = profile.base_weight_lbs
    bmr = calculate_bmr_mifflin(
        profile.age, energy_weight, profile.feet, profile.inches, profile.gender
    )
    tdee = round(bmr * get_tdee_multiplier(profile.activity_level))

    # 2. Goal adjustment. Pregnancy is always maintenance, whatever was passed
    #    in, so this function can never produce a deficit for a pregnant client.
    goal = PREGNANCY_GOAL if pregnant else profile.primary_goal
    intensity = profile.fat_loss_type if goal == "Fat Loss" else None
    goal_calories, adjustment = calculate_target_calories(tdee, goal, intensity)

    # 3. Life-stage calories are additive and sit on top of the goal math, so
    #    a nursing client's deficit comes out of HER maintenance, never out of
    #    the energy needed to make milk.
    add = life_stage_calorie_add(stage, profile.trimester)
    unfloored = goal_calories + add
    target_calories = unfloored

    # 4. Nursing minimum.
    floor_applied = False
    if nursing and target_calories < NURSING_MIN_CALORIES:
        target_calories = NURSING_MIN_CALORIES
        floor_applied = True

    # 5. Macros by the standing rules.
    anchor, _mult = PROTEIN_RULES.get(goal, DEFAULT_PROTEIN_RULE)
    current_for_protein = energy_weight if pregnant else profile.weight_lbs
    formula_protein = calculate_protein(goal, current_for_protein, profile.goal_weight_lbs)
    if anchor == "goal":
        anchor_weight, anchor_label = profile.goal_weight_lbs, "goal weight"
    elif pregnant and profile.pre_pregnancy_weight_lbs:
        anchor_weight, anchor_label = current_for_protein, "pre-pregnancy weight"
    else:
        anchor_weight, anchor_label = current_for_protein, "current bodyweight"

    fat_pct = fat_pct_from_slider(fat_carb_balance)
    fat_g, carb_g = split_fat_and_carbs(target_calories, formula_protein, fat_pct)

    # 6. Protein override.
    protein_g = formula_protein
    overridden = False
    override = profile.protein_override_g
    if override and override != formula_protein:
        fat_g, carb_g = redistribute_protein_change(formula_protein, override, fat_g, carb_g)
        protein_g = override
        overridden = True

    timeframe = None if pregnant else estimate_timeframe(
        profile.weight_lbs, profile.goal_weight_lbs, goal
    )

    water_oz = estimate_water_oz(profile.weight_lbs, profile.activity_level)
    if pregnant:
        water_oz += WATER_PREGNANCY_BUMP_OZ
    elif nursing:
        water_oz += WATER_NURSING_BUMP_OZ

    # Pregnancy context: BMI category and gain range need the PRE-pregnancy
    # weight; from current weight they would be biased, so they are left blank.
    pre_bmi = pre_cat = gain_range = gain_so_far = None
    used_pre = bool(pregnant and profile.pre_pregnancy_weight_lbs)
    if used_pre:
        pre_bmi = calculate_bmi(profile.pre_pregnancy_weight_lbs, profile.feet, profile.inches)
        pre_cat = bmi_category(pre_bmi)
        gain_range = GESTATIONAL_GAIN_RANGES[pre_cat]
        gain_so_far = round(profile.weight_lbs - profile.pre_pregnancy_weight_lbs, 1)

    plan = NutritionPlan(
        bmr=bmr,
        tdee=tdee,
        target_calories=target_calories,
        adjustment=adjustment,
        protein_g=protein_g,
        fat_g=fat_g,
        carb_g=carb_g,
        fat_pct=fat_pct,
        timeframe=timeframe,
        water_oz=water_oz,
        fiber_g=estimate_fiber_g(target_calories),
        life_stage=stage,
        trimester=profile.trimester if pregnant else None,
        goal_calories=goal_calories,
        life_stage_add=add,
        floor_applied=floor_applied,
        unfloored_calories=unfloored,
        energy_weight_lbs=energy_weight,
        used_pre_pregnancy_weight=used_pre,
        pre_pregnancy_bmi=pre_bmi,
        pre_pregnancy_bmi_category=pre_cat,
        gain_range=gain_range,
        gain_so_far=gain_so_far,
        formula_protein_g=formula_protein,
        protein_overridden=overridden,
        protein_anchor_weight_lbs=anchor_weight,
        protein_anchor_label=anchor_label,
    )
    plan.warnings = collect_warnings(profile, plan)
    return plan


def collect_warnings(profile: ClientProfile, plan: NutritionPlan) -> list[str]:
    """Non-blocking advisories for the trainer's professional judgment."""
    warnings: list[str] = []
    pregnant = plan.life_stage == LIFE_STAGE_PREGNANT
    nursing = plan.life_stage == LIFE_STAGE_NURSING

    if plan.carb_g < 0:
        warnings.append(
            f"**Carbohydrates calculated below zero ({plan.carb_g}g).** Protein and fat "
            f"targets exceed total calories. Slide toward **Carbs** to reduce fat, or "
            f"revisit the calorie target."
        )
    elif plan.carb_g < LOW_CARB_WARNING_THRESHOLD_G:
        warnings.append(
            f"**Carbohydrates are very low ({plan.carb_g}g).** Below "
            f"{LOW_CARB_WARNING_THRESHOLD_G}g, most clients report reduced training "
            f"performance. Consider sliding toward **Carbs**."
        )

    if plan.target_calories < plan.bmr:
        warnings.append(
            f"**Target calories ({plan.target_calories}) fall below estimated BMR "
            f"({plan.bmr:.0f}).** Review before issuing this plan."
        )

    ppl = plan.protein_per_lb(profile.weight_lbs)
    if ppl > 1.5:
        warnings.append(
            f"**Protein is {ppl}g per lb of current bodyweight** — higher than the "
            f"typical 0.7–1.2g/lb working range."
        )

    if plan.timeframe and plan.timeframe[2] > 78:
        warnings.append(
            f"**Estimated timeframe is {plan.timeframe[2]} weeks.** Long horizons "
            f"usually benefit from staged targets rather than one continuous phase."
        )

    # ---- protein override ----
    if plan.protein_overridden and plan.protein_anchor_weight_lbs:
        per_lb = plan.protein_g / plan.protein_anchor_weight_lbs
        if per_lb < PROTEIN_OVERRIDE_WARN_G_PER_LB:
            warnings.append(
                f"**Protein override is low ({plan.protein_g}g = {per_lb:.2f}g per lb of "
                f"{plan.protein_anchor_label}).** Below about "
                f"{PROTEIN_OVERRIDE_WARN_G_PER_LB}g/lb, lean mass is less protected. "
                f"Confirm this is intentional."
            )

    # ---- nursing ----
    if nursing and plan.floor_applied:
        warnings.append(
            f"**Calories held at the {NURSING_MIN_CALORIES:,} nursing minimum.** The goal "
            f"math came out at {plan.unfloored_calories:,}; eating below about "
            f"{NURSING_MIN_CALORIES:,} can put milk supply at risk. Expect slower "
            f"progress than the standard estimate."
        )
    if nursing and profile.primary_goal == "Fat Loss":
        weekly = abs(plan.daily_calorie_delta) * 7 / 3500
        note = (
            "**Fat loss while nursing.** General guidance is to wait until milk supply "
            "is established (around 2 months postpartum) and to keep loss gradual — no "
            f"more than about {NURSING_MAX_LOSS_LBS_PER_WEEK} lb per week. Watch milk "
            "supply and energy, and ease off if either dips."
        )
        if weekly > NURSING_MAX_LOSS_LBS_PER_WEEK:
            note += (f" This plan projects ~{weekly:.1f} lb/week — consider a lower "
                     f"intensity.")
        warnings.append(note)

    # ---- pregnancy ----
    if pregnant:
        if not plan.used_pre_pregnancy_weight and (plan.trimester or 0) >= 2:
            warnings.append(
                "**Using current weight for the energy estimate.** Add her "
                "pre-pregnancy weight for a more accurate target and to see her "
                "recommended weight-gain range."
            )
        if plan.pre_pregnancy_bmi_category == BMI_OBESE:
            warnings.append(
                "**Pre-pregnancy BMI is in the obese range.** The standard trimester "
                "increase is applied, but guidance for this group is still debated — "
                "some research suggests the extra calories may not be needed. Her OB "
                "or a registered dietitian should direct her target."
            )
        elif plan.pre_pregnancy_bmi_category == BMI_UNDERWEIGHT:
            warnings.append(
                "**Pre-pregnancy BMI is in the underweight range.** Her needs may be "
                "higher than the standard increase. Her OB or a registered dietitian "
                "should direct her target."
            )
        if plan.gain_range and plan.gain_so_far is not None:
            if plan.gain_so_far > plan.gain_range[1]:
                warnings.append(
                    f"**Weight gain so far (+{plan.gain_so_far:g} lbs) is above the "
                    f"recommended total range ({plan.gain_range[0]}–{plan.gain_range[1]} "
                    f"lbs).** Do not restrict calories — flag it for her OB or dietitian."
                )
            elif plan.gain_so_far < -5 and (plan.trimester or 0) >= 2:
                warnings.append(
                    f"**Current weight is {abs(plan.gain_so_far):g} lbs below her "
                    f"pre-pregnancy weight.** Weight loss in the 2nd or 3rd trimester "
                    f"should be flagged to her provider."
                )

    return warnings


def life_stage_gate(profile: ClientProfile) -> Optional[str]:
    """A friendly 'not ready yet' message for an incomplete pregnancy/nursing
    entry, or None when the plan can be generated.

    These are not mistakes, just steps the trainer has not finished, so the UI
    shows them as a prompt rather than as an error.
    """
    if profile.is_pregnant and profile.trimester not in PREGNANCY_CALORIE_ADD:
        return "Select her current trimester to generate the plan."
    if profile.effective_life_stage != LIFE_STAGE_NONE and not profile.provider_cleared:
        return ("Confirm that her healthcare provider has cleared her for a nutrition "
                "and exercise program to generate the plan.")
    return None


def validate_profile(profile: ClientProfile) -> list[str]:
    """Blocking validation. Returns a list of error strings; empty means valid."""
    errors: list[str] = []
    goal = profile.primary_goal

    if goal in LOSS_GOALS and profile.goal_weight_lbs >= profile.weight_lbs:
        errors.append("Goal weight must be **lower** than current weight for Fat Loss.")

    if goal in GAIN_GOALS and profile.goal_weight_lbs <= profile.weight_lbs:
        errors.append(f"Goal weight must be **higher** than current weight for {goal}.")

    delta = abs(profile.goal_weight_lbs - profile.weight_lbs)
    if goal in (LOSS_GOALS | GAIN_GOALS) and delta > 150:
        errors.append(
            f"Goal weight differs from current weight by {delta:.0f} lbs. "
            "Please confirm both entries."
        )

    if goal == "Muscle Gain" and delta > 40:
        errors.append(
            f"A {delta:.0f} lb muscle gain target is outside a realistic single phase. "
            "Consider a staged goal."
        )

    # ---- life stage ----
    gate = life_stage_gate(profile)
    if gate:
        errors.append(gate)

    if profile.is_pregnant:
        if goal != PREGNANCY_GOAL:
            errors.append(
                "During pregnancy the plan is **Maintenance plus the trimester "
                "increase** — weight-change goals are not used."
            )
        pre = profile.pre_pregnancy_weight_lbs
        if pre is not None:
            if not 80 <= pre <= 500:
                errors.append("Pre-pregnancy weight must be between 80 and 500 lbs.")
            elif abs(profile.weight_lbs - pre) > 100:
                errors.append(
                    f"Current weight differs from pre-pregnancy weight by "
                    f"{abs(profile.weight_lbs - pre):.0f} lbs. Please confirm both entries."
                )

    # ---- protein override ----
    override = profile.protein_override_g
    if override is not None:
        if not PROTEIN_OVERRIDE_MIN_G <= override <= PROTEIN_OVERRIDE_MAX_G:
            errors.append(
                f"Protein override must be between {PROTEIN_OVERRIDE_MIN_G} and "
                f"{PROTEIN_OVERRIDE_MAX_G} grams."
            )
        else:
            minimum = minimum_protein_g(profile)
            if minimum is not None and override < minimum:
                stage = "pregnancy" if profile.is_pregnant else "nursing"
                errors.append(
                    f"Protein override ({override}g) is below the recommended minimum "
                    f"for {stage} (**{minimum}g**). Raise it to at least {minimum}g."
                )

    return errors
