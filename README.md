# Client Nutrition Report — Burn Boot Camp

Streamlit app that turns a client's details into calorie and macro targets and
a branded, client-ready PDF.

## Files

| File | Purpose |
|---|---|
| `nutrition_report_app.py` | The app (run this) |
| `nutrition_core.py` | All formulas and data models. No UI code. |
| `pdf_report.py` | PDF generation and the shared client-facing wording |
| `client_file.py` | Saved client file: profile + plan history |
| `batch.py` | Batch mode: CSV in, ZIP of PDFs out |
| `burn_boot_camp_logo.png` | Logo (must sit beside the .py files) |
| `.streamlit/config.toml` | Pins the light theme |
| `requirements.txt` | Dependencies, pinned to the versions this was tested on |
| `test_regression.py` | Test suite (see below) |

## Run locally

```bash
pip install -r requirements.txt
streamlit run nutrition_report_app.py
```

## Deploy (Streamlit Community Cloud)

Upload every file above to the GitHub repo, keeping them in the same folder.
`requirements.txt` pins exact versions, so the first deploy after an update
reinstalls dependencies (2–3 minutes).

## Tests

```bash
python test_regression.py
```

Expected: zero mismatches and zero failures in every block.

- 17,500 input combinations against the original formulas
- display helpers, hydration/fiber, sample day, batch mode
- pregnancy, nursing, protein override and the client file
- progress tracking: totals, pace, percent to goal, chart rules, PDF

The progress block reads text back out of the PDF with `pymupdf` if it is
installed (`pip install pymupdf`); without it those text checks are skipped.

---

## How the numbers are built

Steps 1, 2 and 5 are the original calculations and are unchanged. Steps 3, 4
and 6 only do anything when they are switched on.

1. **BMR** — Mifflin-St Jeor → **TDEE** = BMR × activity multiplier
2. **Goal adjustment** — Fat Loss 90 / 85 / 80% of TDEE (Low / Moderate /
   Aggressive), Muscle Gain +10%, Recomp −5%, Maintenance 0%, Reverse Diet +5%
3. **Pregnancy or nursing calories are added on top** (see below)
4. **Nursing minimum** of 1,800 calories
5. **Macros** — protein by goal rule, fat as a % of total calories from the
   balance slider (20–40%, centered on 30%), carbs take the remainder
6. **Protein override** (optional) — the calories freed are split evenly
   between fat and carbs, so total calories do not move

### Pregnancy and nursing

Shown only for female clients, in the **Life Stage** section.

| | Calories added per day | Notes |
|---|---|---|
| Pregnant, 1st trimester | +0 | |
| Pregnant, 2nd trimester | +340 | |
| Pregnant, 3rd trimester | +450 | |
| Nursing | +500 | assumes mostly breast milk; floor of 1,800 |

These are **fixed amounts, not percentages** — the energy cost of a pregnancy
or of making milk does not scale with the mother's size.

- **Pregnancy is always maintenance + the trimester amount.** The goal selector
  locks; fat loss, recomp, reverse diet and muscle gain are not generated.
  `build_plan()` enforces this even if a weight-change goal is passed in.
- **Energy needs in pregnancy are estimated from pre-pregnancy weight** when it
  is entered, so fetal and fluid weight are not double-counted on top of the
  trimester increase. If it is left blank, current weight is used.
- **Goal weight and timeframe are replaced** by the recommended total weight
  gain for her pre-pregnancy BMI: under 18.5 → 28–40 lb, 18.5–24.9 → 25–35 lb,
  25–29.9 → 15–25 lb, 30+ → 11–20 lb (single baby).
- **Nursing keeps every goal.** The goal adjustment is applied to TDEE first
  and the 500 is added afterwards, so a deficit comes out of her own
  maintenance, never out of milk production. The target never drops below 1,800.
- **Provider clearance is required.** Until the trainer confirms she has been
  cleared for a nutrition and exercise program, no plan is generated. Changing
  the life-stage choice clears the confirmation.
- The report gains a short plain-English section explaining the adjustment,
  and a stronger disclaimer naming her OB / dietitian as the authority.

Sources: Dietary Reference Intakes as published by the Academy of Nutrition and
Dietetics (pregnancy increments), NIH/NICHD and CDC (lactation), Institute of
Medicine 2009 guidelines used by ACOG and CDC (weight-gain ranges). All values
live in one labeled block near the top of `nutrition_core.py`.

Trainer-only flags (shown on screen, never printed): pre-pregnancy BMI of 30+
(guidance for this group is debated), BMI under 18.5, gain above the
recommended range, weight below pre-pregnancy weight in the 2nd/3rd trimester,
fat loss while nursing, and the nursing floor being applied.

### Protein override

**Fine-tune → Set protein manually.** For clients who cannot realistically eat
what the standard rule gives. Enter the grams; the difference is split evenly
between fat and carbs and total calories stay exactly where they were. The
report's reasoning text explains the adjustment. A warning appears below
0.7 g/lb, and while pregnant or nursing the number cannot go below the protein
RDA for that stage (1.1 / 1.3 g per kg).

---

## Tracking progress without a database

**Save client file** downloads a small `.json` file holding the client's
details and a dated record of the plan. At the next session, load it from
**Returning client?** at the top of the page, update her weight, and the
**Progress** tab shows what changed. Saving again adds the new plan to the
history (one entry per date), so only the latest file needs keeping.

What the Progress tab shows for a returning client:

| Item | Detail |
|---|---|
| Since first plan | Total weight change since the oldest saved plan |
| Since last plan | Change since the most recent saved plan, and how long ago |
| Goal progress | Share of the way from the first plan's weight to the current goal weight (fat loss, muscle gain and reverse diet only) |
| Weekly pace | Change per week since the last plan, next to the rate that plan assumed |
| Weight chart | Appears once there are three weigh-ins (two saved plans plus today), with the goal weight as a dashed line |
| Plan changes | Calories and macros in the last plan against this one |
| All saved plans | Every saved plan in a table |

The "plan" pace is the same planning rate the goal timeframe uses
(`TIMEFRAME_RATES`: 0.75 lb/week fat loss, 0.40 lb/week muscle gain);
maintenance and recomposition expect steady weight. Pace is held back until a
week has passed, and is not shown during pregnancy. None of this feeds back
into a plan: history is display only.

The PDF adds a "Since You Started" line to the client profile and, with three
or more weigh-ins, a "Your Progress" chart above the weekly check-in table.
The chart is left out of pregnancy reports.

Nothing is stored on a server: member details stay in the files on the
trainer's computer. Files saved by the earlier version of the app still load.

Trainer name, email and gym are kept in the page address — bookmark the page
after filling them in and they are remembered.

## Batch mode columns

`name, age, gender, feet, inches, weight, goal_weight, activity, goal,
intensity, meals, review, notes, life_stage, trimester, pre_pregnancy_weight,
provider_cleared, protein_override`

Order is flexible and headers are matched loosely. Rows that fail validation
(for example a pregnancy row without `provider_cleared = yes`) are skipped with
the reason shown.

## Safety note

This tool gives general educational guidance. It is not medical or dietetic
advice. Prenatal and postpartum nutrition sit at the edge of a trainer's scope
of practice: the clearance step, the locked pregnancy goal, the nursing floor
and the report wording are there so the app supports a provider-cleared program
rather than replacing the provider.
