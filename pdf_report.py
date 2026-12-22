"""
pdf_report.py
-------------
Branded PDF generation for the Client Nutrition Report, plus the shared
client-facing wording (reasoning and pregnancy / nursing explanations) used by
the app, the PDF and the email draft so the three can never drift apart.
"""

from __future__ import annotations

import datetime
import io
from html import escape as _html_escape
from pathlib import Path
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable, Image, KeepTogether, Paragraph,
    SimpleDocTemplate, Spacer, Table, TableStyle,
)
from reportlab.lib.utils import ImageReader
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, String
from reportlab.pdfbase.pdfmetrics import stringWidth

from client_file import plan_snapshot, progress_summary
from nutrition_core import (
    LACTATION_CALORIE_ADD, LIFE_STAGE_NURSING, LIFE_STAGE_PREGNANT,
    NURSING_MIN_CALORIES, PREGNANCY_CALORIE_ADD, PREGNANCY_GOAL,
    PROTEIN_OVERRIDE_WARN_G_PER_LB, TRIMESTER_LABELS,
    ClientProfile, NutritionPlan,
)


def esc(text: str) -> str:
    """Escape user-supplied text before it enters a ReportLab Paragraph.

    ReportLab parses a mini-HTML in Paragraphs, so an unescaped '<' or '&' in a
    client name or note can garble output or raise a parse error mid-render.
    Every free-text value that reaches a Paragraph must pass through here.
    """
    return _html_escape(str(text or ""), quote=False)


# ---- Burn Boot Camp palette ----
BRAND_BLUE = colors.HexColor("#00B2E2")
DEEP_NAVY = colors.HexColor("#0A3D55")
LIGHT_GREY = colors.HexColor("#F4FBFE")
MID_GREY = colors.HexColor("#4A6472")
BORDER_GREY = colors.HexColor("#BEE9F7")

LOGO_PATH = Path(__file__).resolve().parent / "burn_boot_camp_logo.png"
LOGO_TARGET_WIDTH = 2.3 * inch


def _logo_flowable() -> Optional[Image]:
    """Load the logo at its true aspect ratio. Returns None if unavailable."""
    if not LOGO_PATH.exists():
        return None
    try:
        reader = ImageReader(str(LOGO_PATH))
        native_w, native_h = reader.getSize()
        height = LOGO_TARGET_WIDTH * (native_h / native_w)
        return Image(str(LOGO_PATH), width=LOGO_TARGET_WIDTH, height=height)
    except Exception:
        return None


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "RTitle", parent=base["Heading1"], fontSize=22, leading=26,
            textColor=DEEP_NAVY, alignment=TA_LEFT, spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "RSubtitle", parent=base["Normal"], fontSize=10,
            textColor=MID_GREY, spaceAfter=2,
        ),
        "heading": ParagraphStyle(
            "RHeading", parent=base["Heading2"], fontSize=12.5, leading=15,
            textColor=BRAND_BLUE, spaceBefore=9, spaceAfter=3,
        ),
        "body": ParagraphStyle(
            "RBody", parent=base["Normal"], fontSize=10, leading=14,
            textColor=DEEP_NAVY,
        ),
        "small": ParagraphStyle(
            "RSmall", parent=base["Normal"], fontSize=8.5, leading=11,
            textColor=MID_GREY,
        ),
        "cell": ParagraphStyle(
            "RCell", parent=base["Normal"], fontSize=9.5, leading=12.5,
            textColor=DEEP_NAVY,
        ),
        "bignum": ParagraphStyle(
            "RBigNum", parent=base["Normal"], fontSize=19, leading=22,
            textColor=DEEP_NAVY, alignment=TA_CENTER,
        ),
        "biglabel": ParagraphStyle(
            "RBigLabel", parent=base["Normal"], fontSize=7.5, leading=10,
            textColor=MID_GREY, alignment=TA_CENTER,
        ),
    }


def _metric_row(items: list[tuple[str, str]], s: dict, accent_last: bool = True) -> Table:
    """A row of boxed metric cards."""
    # On the blue accent card the grey label is hard to read, so it goes navy.
    accent_label = ParagraphStyle("RBigLabelAccent", parent=s["biglabel"],
                                  textColor=DEEP_NAVY)
    cells = []
    for idx, (label, value) in enumerate(items):
        on_accent = accent_last and idx == len(items) - 1
        cells.append([
            Paragraph(value, s["bignum"]),
            Paragraph(f"<b>{label.upper()}</b>" if on_accent else label.upper(),
                      accent_label if on_accent else s["biglabel"]),
        ])

    col_w = 6.6 * inch / max(1, len(items))
    inner = [Table(c, colWidths=[col_w - 0.15 * inch]) for c in
             [[[cell[0]], [cell[1]]] for cell in cells]]
    for t in inner:
        t.setStyle(TableStyle([
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ]))

    outer = Table([inner], colWidths=[col_w] * len(items))
    style = [
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_GREY),
        ("INNERGRID", (0, 0), (-1, -1), 0.75, BORDER_GREY),
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_GREY),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if accent_last:
        style += [
            ("BACKGROUND", (-1, 0), (-1, -1), BRAND_BLUE),
            ("BOX", (-1, 0), (-1, -1), 0.75, BRAND_BLUE),
        ]
    outer.setStyle(TableStyle(style))
    return outer


def _macro_bar(plan: NutritionPlan) -> Optional[Table]:
    """Horizontal proportional bar showing macro calorie split."""
    pcts = plan.macro_percentages()
    total = sum(pcts.values())
    if total <= 0:
        return None

    full_width = 6.9 * inch
    order = [("Protein", DEEP_NAVY), ("Fat", BRAND_BLUE), ("Carbs", colors.HexColor("#B5E7F7"))]

    widths, labels, style = [], [], []
    for idx, (name, color) in enumerate(order):
        pct = pcts[name]
        if pct <= 0:
            continue
        widths.append(full_width * pct / 100.0)
        text_hex = "#FFFFFF" if name != "Carbs" else "#0A3D55"
        labels.append(Paragraph(
            f'<font color="{text_hex}" size="8"><b>{name} {pct:.0f}%</b></font>',
            ParagraphStyle("bar", alignment=TA_CENTER, fontSize=8, leading=10),
        ))
        style.append(("BACKGROUND", (idx, 0), (idx, 0), color))

    if not widths:
        return None

    bar = Table([labels], colWidths=widths, rowHeights=[0.28 * inch])
    bar.setStyle(TableStyle(style + [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return bar


def _info_table(rows: list[tuple[str, str]], s: dict) -> Table:
    data = [[Paragraph(f"<b>{k}</b>", s["cell"]), Paragraph(v, s["cell"])] for k, v in rows]
    t = Table(data, colWidths=[1.6 * inch, 5.3 * inch])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER_GREY),
    ]))
    return t


def _callout(html: str, s: dict, strong: bool = False) -> Table:
    """A tinted, bordered callout box that wraps its text cleanly."""
    style = ParagraphStyle(
        "Callout", parent=s["body"], fontSize=9.5, leading=13,
        textColor=DEEP_NAVY,
    )
    t = Table([[Paragraph(html, style)]], colWidths=[6.9 * inch])
    bg = colors.HexColor("#E8F8FD")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("BOX", (0, 0), (-1, -1), 0.75, BRAND_BLUE if strong else BORDER_GREY),
        ("LINEBEFORE", (0, 0), (0, -1), 3, BRAND_BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _anchor_table(plan: NutritionPlan, s: dict) -> Table:
    """Three columns of single-food portion equivalents per macro."""
    anchors = plan.food_anchors()
    head = ParagraphStyle("AHead", parent=s["cell"], fontSize=9.5,
                          textColor=colors.white, alignment=TA_CENTER, leading=12)
    item = ParagraphStyle("AItem", parent=s["cell"], fontSize=9, leading=13,
                          alignment=TA_CENTER)

    headers = [
        Paragraph(f"<b>PROTEIN · {plan.protein_g}g</b>", head),
        Paragraph(f"<b>FAT · {plan.fat_g:g}g</b>", head),
        Paragraph(f"<b>CARBS · {plan.carb_g:g}g</b>", head),
    ]
    max_rows = max(len(anchors["protein"]), len(anchors["fat"]), len(anchors["carb"]))
    body_rows = []
    for i in range(max_rows):
        row = []
        for key in ("protein", "fat", "carb"):
            col = anchors[key]
            row.append(Paragraph(col[i] if i < len(col) else "", item))
        body_rows.append(row)

    data = [headers] + body_rows
    col_w = 6.9 * inch / 3
    t = Table(data, colWidths=[col_w] * 3)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), DEEP_NAVY),
        ("BACKGROUND", (1, 0), (1, 0), BRAND_BLUE),
        ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#7FD3EE")),
        ("TEXTCOLOR", (2, 0), (2, 0), colors.white),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_GREY]),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def _tracker_table(plan_date, s: dict) -> Table:
    """A blank 4-week weigh-in / notes grid the client can fill in by hand."""
    import datetime as _dt
    head = ParagraphStyle("THead", parent=s["cell"], fontSize=9,
                          textColor=colors.white, alignment=TA_CENTER, leading=11)
    cell = ParagraphStyle("TCell", parent=s["cell"], fontSize=9,
                          textColor=MID_GREY, alignment=TA_LEFT, leading=11)

    headers = [Paragraph(f"<b>{h}</b>", head)
               for h in ("Week", "Date", "Weigh-In", "How Training / Energy Felt")]
    rows = [headers]
    for wk in range(1, 5):
        d = plan_date + _dt.timedelta(weeks=wk - 1)
        rows.append([
            Paragraph(f"<b>{wk}</b>", cell),
            Paragraph(d.strftime("%b %d"), cell),
            Paragraph("", cell),
            Paragraph("", cell),
        ])

    t = Table(rows, colWidths=[0.7 * inch, 1.0 * inch, 1.2 * inch, 4.0 * inch],
              rowHeights=[0.26 * inch] + [0.42 * inch] * 4)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), DEEP_NAVY),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, 0), 4),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
    ]))
    return t


def _nice_ticks(low: float, high: float, target: int = 4) -> list[float]:
    """Round axis values covering low..high, about `target` of them."""
    span = max(high - low, 1e-6)
    raw = span / target
    step = next((c for c in (0.5, 1, 2, 5, 10, 20, 25, 50, 100) if c >= raw), 100)
    first = int(low // step) * step
    ticks, value = [], first
    while value <= high + step * 0.999:
        ticks.append(value)
        value += step
    return ticks


def _weight_chart(series: list[dict], goal_weight: Optional[float],
                  width: float = 6.9 * inch, height: float = 1.6 * inch) -> Drawing:
    """Weight over time with the goal weight as a dashed line.

    Drawn with ReportLab's own shapes so the report needs no charting library.
    """
    dates = [datetime.date.fromisoformat(p["date"]) for p in series]
    weights = [float(p["weight_lbs"]) for p in series]

    values = weights + ([goal_weight] if goal_weight is not None else [])
    low, high = min(values), max(values)
    pad = max(1.5, (high - low) * 0.16)
    ticks = _nice_ticks(low - pad, high + pad)
    y_min, y_max = ticks[0], ticks[-1]

    left, right, top, bottom = 34, 16, 12, 20
    plot_w, plot_h = width - left - right, height - top - bottom
    inset = 22  # keeps the first and last points off the plot edges
    span_days = max((dates[-1] - dates[0]).days, 1)

    def x_at(d: datetime.date) -> float:
        return left + inset + (plot_w - 2 * inset) * ((d - dates[0]).days / span_days)

    def y_at(w: float) -> float:
        return bottom + plot_h * ((w - y_min) / (y_max - y_min))

    d = Drawing(width, height)
    label_font, bold_font = "Helvetica", "Helvetica-Bold"

    # Horizontal gridlines and their values
    for tick in ticks:
        y = y_at(tick)
        d.add(Line(left, y, left + plot_w, y, strokeColor=BORDER_GREY, strokeWidth=0.5))
        d.add(String(left - 6, y - 2.7, f"{tick:g}", fontName=label_font, fontSize=7.5,
                     fillColor=MID_GREY, textAnchor="end"))

    xs = [x_at(day) for day in dates]
    ys = [y_at(w) for w in weights]

    # Goal line, labelled at whichever end has more room
    if goal_weight is not None:
        gy = y_at(goal_weight)
        d.add(Line(left, gy, left + plot_w, gy, strokeColor=MID_GREY, strokeWidth=0.9,
                   strokeDashArray=[4, 3]))
        label_left = abs(ys[0] - gy) >= abs(ys[-1] - gy)
        d.add(String(left + 4 if label_left else left + plot_w - 4, gy + 3.5,
                     f"Goal {goal_weight:g} lbs", fontName=bold_font, fontSize=7.5,
                     fillColor=MID_GREY, textAnchor="start" if label_left else "end"))

    # The trend line and its points
    flat = [coord for point in zip(xs, ys) for coord in point]
    d.add(PolyLine(flat, strokeColor=BRAND_BLUE, strokeWidth=2.2, strokeLineJoin=1,
                   strokeLineCap=1))
    for i, (x, y) in enumerate(zip(xs, ys)):
        latest = i == len(xs) - 1
        d.add(Circle(x, y, 3.4 if latest else 3.0,
                     fillColor=DEEP_NAVY if latest else colors.white,
                     strokeColor=DEEP_NAVY if latest else BRAND_BLUE, strokeWidth=1.6))

    # Weight values on the first and last points
    for i in (0, len(xs) - 1):
        d.add(String(xs[i], ys[i] + 6.5, f"{weights[i]:g}", fontName=bold_font,
                     fontSize=8.5, fillColor=DEEP_NAVY, textAnchor="middle"))

    # Dates along the bottom: always the first and last, others where they fit
    fmt = "%b '%y" if dates[0].year != dates[-1].year else "%b %d"
    texts = [day.strftime(fmt) for day in dates]
    widths = [stringWidth(t, label_font, 7.5) for t in texts]
    gap = 8
    last_i = len(xs) - 1
    shown = [0]
    for i in range(1, last_i):
        prev = shown[-1]
        clear_prev = xs[i] - widths[i] / 2 >= xs[prev] + widths[prev] / 2 + gap
        clear_last = xs[i] + widths[i] / 2 + gap <= xs[last_i] - widths[last_i] / 2
        if clear_prev and clear_last:
            shown.append(i)
    shown.append(last_i)
    for i in shown:
        d.add(String(xs[i], bottom - 11, texts[i], fontName=label_font, fontSize=7.5,
                     fillColor=MID_GREY, textAnchor="middle"))
    return d


def _progress_sentence(progress: dict) -> str:
    """One client-facing line summarising change since the first plan."""
    first = progress["first"]
    since = datetime.date.fromisoformat(first["date"]).strftime("%b %d, %Y")
    change = progress["total_change"]
    if abs(change) < 0.05:
        text = f"Holding at <b>{progress['weight_now']:g} lbs</b> since {since}"
    else:
        text = (f"<b>{'Down' if change < 0 else 'Up'} {abs(change):g} lbs</b> since {since}")
    if progress["pct_to_goal"]:
        text += f"  ·  <b>{progress['pct_to_goal']}%</b> of the way to your goal"
    return text + "."


def _sample_day_table(plan: NutritionPlan, meals: int, s: dict) -> Optional[Table]:
    """An illustrative day split into named meals with macro amounts."""
    day = plan.sample_day(meals)
    if not day:
        return None

    head = ParagraphStyle("SDHead", parent=s["cell"], fontSize=8.5,
                          textColor=colors.white, alignment=TA_CENTER, leading=11)
    meal = ParagraphStyle("SDMeal", parent=s["cell"], fontSize=9, leading=11)
    idea = ParagraphStyle("SDIdea", parent=s["cell"], fontSize=8.5, leading=11,
                          textColor=MID_GREY)
    num = ParagraphStyle("SDNum", parent=s["cell"], fontSize=9, leading=11,
                         alignment=TA_CENTER)

    headers = [
        Paragraph("<b>Meal</b>", head),
        Paragraph("<b>Idea</b>", head),
        Paragraph("<b>Cal</b>", head),
        Paragraph("<b>P</b>", head),
        Paragraph("<b>F</b>", head),
        Paragraph("<b>C</b>", head),
    ]
    rows = [headers]
    for m in day:
        rows.append([
            Paragraph(f"<b>{esc(m['name'])}</b>", meal),
            Paragraph(esc(m["idea"]), idea),
            Paragraph(f"{m['calories']:,}", num),
            Paragraph(f"{m['protein_g']}", num),
            Paragraph(f"{m['fat_g']}", num),
            Paragraph(f"{m['carb_g']}", num),
        ])

    t = Table(rows, colWidths=[0.95 * inch, 2.75 * inch, 0.75 * inch,
                               0.55 * inch, 0.5 * inch, 0.5 * inch])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), DEEP_NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_GREY]),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GREY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def _page_furniture(canvas, doc):
    """Footer drawn on every page."""
    canvas.saveState()
    canvas.setStrokeColor(BORDER_GREY)
    canvas.setLineWidth(0.5)
    canvas.line(0.6 * inch, 0.58 * inch, letter[0] - 0.6 * inch, 0.58 * inch)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MID_GREY)
    canvas.drawString(0.6 * inch, 0.42 * inch, "Burn Boot Camp  •  Client Nutrition Report")
    canvas.drawRightString(letter[0] - 0.6 * inch, 0.42 * inch, f"Page {doc.page}")
    canvas.restoreState()




# ============================================================
#  SHARED CLIENT-FACING WORDING
#  Used by the app, the PDF and the email draft. Only <b> tags are used so the
#  app can convert them to Markdown and the email can strip them.
# ============================================================

def _anchor_phrase(plan: NutritionPlan) -> str:
    return {
        "goal weight": "your goal weight",
        "pre-pregnancy weight": "your pre-pregnancy weight",
    }.get(plan.protein_anchor_label, "your bodyweight")


def _override_sentence(plan: NutritionPlan) -> str:
    """Explains a trainer-set protein target. Empty when protein follows the rule."""
    if not plan.protein_overridden:
        return ""
    per_lb = (plan.protein_g / plan.protein_anchor_weight_lbs
              if plan.protein_anchor_weight_lbs else 0)
    anchor = _anchor_phrase(plan)

    if plan.protein_g < plan.formula_protein_g:
        text = (f" Your protein target has been set to <b>{plan.protein_g}g</b> — a "
                f"deliberate adjustment to a number you can realistically hit every day.")
        if per_lb >= PROTEIN_OVERRIDE_WARN_G_PER_LB:
            text += (f" At <b>{per_lb:.2f}g per pound of {anchor}</b> it still sits in "
                     f"the range that protects lean mass.")
        text += (" The calories that freed up were split evenly between fat and carbs, "
                 "so your total calories are unchanged.")
        return text

    return (f" Your protein target has been raised to <b>{plan.protein_g}g</b> "
            f"({per_lb:.2f}g per pound of {anchor}) to give recovery and lean mass "
            f"extra support. The calories for it came evenly out of fat and carbs, so "
            f"your total calories are unchanged.")


def build_why_text(profile: ClientProfile, plan: NutritionPlan) -> str:
    """Goal-aware explanation shared by the app, the PDF, and the email draft."""
    pregnant = plan.life_stage == LIFE_STAGE_PREGNANT
    nursing = plan.life_stage == LIFE_STAGE_NURSING
    goal = PREGNANCY_GOAL if pregnant else profile.primary_goal

    # Goal math is described against TDEE; any life-stage calories are
    # explained separately so the two never blur together.
    goal_cal = plan.goal_calories or plan.target_calories
    goal_delta = abs(goal_cal - plan.tdee)
    pct_of_tdee = round(goal_cal / plan.tdee * 100) if plan.tdee else 100
    override = _override_sentence(plan)

    # ---------- Pregnancy ----------
    if pregnant:
        basis = (", calculated from your pre-pregnancy weight"
                 if plan.used_pre_pregnancy_weight else "")
        text = (f"We estimated your daily energy needs at {plan.tdee:,} calories — your BMR "
                f"({plan.bmr:.0f}) scaled for your activity level{basis}.")
        label = TRIMESTER_LABELS.get(plan.trimester, "")
        if plan.life_stage_add:
            text += (f" Your {label} trimester adds <b>{plan.life_stage_add} calories a "
                     f"day</b>, for a daily target of <b>{plan.target_calories:,}</b>.")
        else:
            text += (f" In the {label} trimester no extra calories are needed, so your "
                     f"daily target matches that estimate at "
                     f"<b>{plan.target_calories:,}</b>.")
        text += (" This plan is built to fuel you and your baby well; weight-loss "
                 "targets are not used during pregnancy.")
        if override:
            return text + override
        return text + (f" Protein is set from {_anchor_phrase(plan)} to support your own "
                       f"tissue and your baby's growth.")

    # ---------- Goal sentence (wording unchanged from the original report) ----------
    protein = ""
    if goal == "Fat Loss" and profile.fat_loss_type:
        text = (
            f"We calculated your BMR ({plan.bmr:.0f} cal) and estimated your daily "
            f"expenditure at {plan.tdee} cal. For a <b>{profile.fat_loss_type}</b> fat loss "
            f"approach, calories are set at <b>{pct_of_tdee}% of your TDEE</b> — a daily "
            f"deficit of about {goal_delta} calories."
        )
        protein = (" Protein is anchored to your goal weight to help protect lean mass "
                   "while you are in a deficit.")
    elif goal == "Muscle Gain":
        text = (
            f"We calculated your BMR ({plan.bmr:.0f} cal) and estimated your daily "
            f"expenditure at {plan.tdee} cal, then applied a controlled surplus of about "
            f"{goal_delta} calories per day. This supports muscle growth "
            f"while limiting unnecessary fat gain."
        )
        protein = (" Protein is set from your current bodyweight to supply the raw "
                   "material for new tissue.")
    elif goal == "Reverse Diet":
        text = (
            f"We calculated your BMR ({plan.bmr:.0f} cal) and estimated your daily "
            f"expenditure at {plan.tdee} cal. Calories are then raised gradually — about "
            f"{goal_delta} above your estimate — to help restore energy "
            f"and metabolic rate after a period of dieting, without a sharp rebound."
        )
    elif goal == "Body Recomposition":
        text = (
            f"We calculated your BMR ({plan.bmr:.0f} cal) and estimated your daily "
            f"expenditure at {plan.tdee} cal, then applied a small deficit of about "
            f"{goal_delta} calories. Paired with consistent resistance "
            f"training and high protein, this supports losing fat and building muscle at "
            f"the same time."
        )
    else:
        text = (
            f"We calculated your BMR ({plan.bmr:.0f} cal) and estimated your daily expenditure "
            f"at {plan.tdee} cal. Your calories are set at maintenance to support training "
            f"performance and long-term consistency without driving weight change."
        )

    # ---------- Nursing ----------
    if nursing:
        if plan.floor_applied:
            text += (f" Because you are nursing, we add {plan.life_stage_add} calories a day "
                     f"for milk production and hold your target at "
                     f"<b>{plan.target_calories:,}</b> — the minimum we use while nursing "
                     f"to protect milk supply.")
        else:
            text += (f" Because you are nursing, we then add <b>{plan.life_stage_add} "
                     f"calories a day</b> for milk production, for a daily target of "
                     f"<b>{plan.target_calories:,}</b>.")

    return text + (override or protein)


def build_life_stage_text(profile: ClientProfile, plan: NutritionPlan) -> Optional[dict]:
    """The short educational explanation of a pregnancy / nursing adjustment.

    Returns {"title", "paragraphs", "provider_note"} or None when no life
    stage applies. Written for the member: what changed, why, and what to
    expect next.
    """
    if plan.life_stage == LIFE_STAGE_PREGNANT:
        label = TRIMESTER_LABELS.get(plan.trimester, "")
        t2, t3 = PREGNANCY_CALORIE_ADD[2], PREGNANCY_CALORIE_ADD[3]
        paragraphs = []

        if plan.life_stage_add:
            paragraphs.append(
                f"<b>What changed:</b> in the {label} trimester your body needs about "
                f"<b>{plan.life_stage_add} extra calories a day</b>. We add that to your "
                f"usual maintenance needs ({plan.tdee:,}) for a daily target of "
                f"<b>{plan.target_calories:,}</b>."
            )
        else:
            paragraphs.append(
                f"<b>What changed:</b> nothing yet, and that is by design. In the {label} "
                f"trimester your energy needs are about the same as before pregnancy, so "
                f"your target stays at your maintenance level of "
                f"<b>{plan.target_calories:,}</b>."
            )

        paragraphs.append(
            f"<b>Why a set number and not a percentage:</b> the energy a growing baby "
            f"needs is about the same whatever your size, so the standard guidance is a "
            f"fixed amount per trimester — <b>+0</b> in the 1st, <b>+{t2}</b> in the 2nd, "
            f"<b>+{t3}</b> in the 3rd. We will update your target as you move from one "
            f"trimester to the next."
        )

        if plan.gain_range:
            lo, hi = plan.gain_range
            gain = (f"<b>Healthy weight gain:</b> based on your pre-pregnancy BMI of "
                    f"{plan.pre_pregnancy_bmi:g}, the recommended total gain across the "
                    f"whole pregnancy is <b>{lo}–{hi} lbs</b>.")
            if plan.gain_so_far is not None and 0 < plan.gain_so_far <= hi:
                gain += f" You are {plan.gain_so_far:g} lbs above your starting weight so far."
        else:
            gain = ("<b>Healthy weight gain:</b> the recommended total across a pregnancy "
                    "depends on your weight before it, and ranges from 11–20 lbs to "
                    "28–40 lbs. Your provider can tell you where you fall.")
        paragraphs.append(gain)

        return {
            "title": "Your Pregnancy Adjustment",
            "paragraphs": paragraphs,
            "provider_note": (
                "Prepared after confirming that your healthcare provider has cleared you "
                "for a nutrition and exercise program. These figures assume one baby. "
                "Your OB, midwife, or a registered dietitian is the authority on your "
                "nutrition during pregnancy — if their guidance differs from anything "
                "here, follow theirs."
            ),
        }

    if plan.life_stage == LIFE_STAGE_NURSING:
        if plan.floor_applied:
            first = (
                f"<b>What changed:</b> making breast milk uses roughly "
                f"<b>{LACTATION_CALORIE_ADD} calories a day</b>, so we add that on top of "
                f"your goal calories. That came out below our nursing minimum, so your "
                f"target is held at <b>{plan.target_calories:,}</b>."
            )
        else:
            first = (
                f"<b>What changed:</b> making breast milk uses roughly "
                f"<b>{LACTATION_CALORIE_ADD} calories a day</b>, so we add that on top of "
                f"your goal calories ({plan.goal_calories:,}) for a daily target of "
                f"<b>{plan.target_calories:,}</b>."
            )
        return {
            "title": "Your Nursing Adjustment",
            "paragraphs": [
                first,
                (f"<b>Those calories are protected:</b> any deficit in your plan comes out "
                 f"of your own maintenance needs, never out of what your body uses to make "
                 f"milk. We also keep your target at or above "
                 f"<b>{NURSING_MIN_CALORIES:,} calories</b>, because eating less than that "
                 f"can reduce milk supply."),
                ("<b>This number will come down:</b> it assumes your baby is fed mostly "
                 "breast milk. As your baby starts solid foods (around six months) and "
                 "nurses less, you will need fewer extra calories — tell your coach so we "
                 "can adjust."),
            ],
            "provider_note": (
                "Prepared after confirming that your healthcare provider has cleared you "
                "for a nutrition and exercise program. Your doctor, a lactation "
                "consultant, or a registered dietitian is the authority on your nutrition "
                "while nursing — if their guidance differs from anything here, follow "
                "theirs. If your milk supply or energy drops, tell them and your coach."
            ),
        }

    return None


DISCLAIMER_STANDARD = (
    "This report provides general educational guidance based on evidence-based "
    "nutrition principles. It is not medical or dietetic advice and does not replace "
    "care from a physician or registered dietitian. Clients with medical conditions, "
    "who are pregnant or nursing, or who take prescription medication should consult "
    "their healthcare provider before changing their nutrition."
)
DISCLAIMER_LIFE_STAGE = (
    "This report provides general educational guidance based on evidence-based "
    "nutrition principles, including published calorie guidance for pregnancy and "
    "breastfeeding. It is not medical or dietetic advice and does not replace care "
    "from your physician, midwife, or a registered dietitian. If you have a medical "
    "condition (including gestational diabetes or high blood pressure), are carrying "
    "more than one baby, or take prescription medication, your healthcare provider "
    "should direct your nutrition."
)


def disclaimer_text(plan: NutritionPlan) -> str:
    if plan.life_stage in (LIFE_STAGE_PREGNANT, LIFE_STAGE_NURSING):
        return DISCLAIMER_LIFE_STAGE
    return DISCLAIMER_STANDARD


MEMBER_GUIDE = [
    ("BMR — Basal Metabolic Rate",
     "The energy your body uses at complete rest: breathing, circulation, temperature "
     "regulation, brain function. It is the floor of your daily needs before any activity."),
    ("TDEE — Total Daily Energy Expenditure",
     "Your BMR plus everything else — training, walking, daily life, and digesting food. "
     "It is the best estimate of what you actually burn in a full day, and it is the number "
     "your calorie target is built from."),
    ("Protein — 4 calories per gram",
     "Preserves and builds muscle, drives recovery, and is the most filling of the three "
     "macros. It is set first because it has the least room to compromise. Sources: chicken, "
     "lean beef, fish, eggs, Greek yogurt, cottage cheese, whey, tofu, lentils."),
    ("Fat — 9 calories per gram",
     "Supports hormone production, brain health, and absorption of vitamins A, D, E, and K. "
     "The most calorie-dense macro, so small measuring errors add up fast. Sources: olive "
     "oil, avocado, nuts, seeds, whole eggs, salmon."),
    ("Carbohydrates — 4 calories per gram",
     "Your primary training fuel. Carbs refill muscle glycogen, which powers hard efforts "
     "and repeat sets. Cutting them too low usually shows up as flat, sluggish workouts. "
     "Sources: rice, potatoes, oats, fruit, beans, whole grains."),
    ("How to use these numbers",
     "Treat them as a starting point, not a prescription. Track consistently for two to "
     "three weeks, then judge by real feedback — bodyweight trend, training performance, "
     "hunger, sleep, energy — and adjust from there. Hitting your targets roughly right "
     "most days beats hitting them perfectly for four days and then quitting."),
]


def _parse_date(value, fallback: datetime.date) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value) if value else fallback
    except (ValueError, TypeError):
        return fallback


def generate_pdf(profile: ClientProfile, plan: NutritionPlan,
                 trainer_name: str = "", include_member_guide: bool = True,
                 trainer_email: str = "", gym_location: str = "",
                 show_food_anchors: bool = True,
                 show_sample_day: bool = True,
                 show_tracker: bool = True,
                 previous: Optional[dict] = None,
                 history: Optional[list[dict]] = None) -> io.BytesIO:
    """Build the report and return a seek(0) BytesIO buffer.

    `previous` is an optional earlier plan snapshot (see client_file.py); when
    given, the profile shows the weight change since that plan.

    `history` is the client's full list of saved plan snapshots. With it the
    profile also shows the change since the first plan, and once there are
    enough weigh-ins the report includes a weight chart.

    The story flows continuously rather than forcing page breaks, with
    KeepTogether guards around each block, so extra content (a pregnancy or
    nursing explanation, long coach notes) never strands a heading or leaves
    a nearly empty page.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter,
        rightMargin=0.6 * inch, leftMargin=0.6 * inch,
        topMargin=0.5 * inch, bottomMargin=0.75 * inch,
        title=f"Nutrition Report - {profile.client_name or 'Client'}",
        author="Burn Boot Camp",
        subject="Client Nutrition Report",
    )
    s = _styles()
    story = []

    pregnant = plan.life_stage == LIFE_STAGE_PREGNANT
    nursing = plan.life_stage == LIFE_STAGE_NURSING
    trimester_label = TRIMESTER_LABELS.get(plan.trimester, "")

    progress = progress_summary(history, plan_snapshot(profile, plan)) if history else None
    if progress and previous is None:
        previous = progress["previous"]

    guide_heading = ParagraphStyle(
        "GuideHeading", parent=s["heading"], fontSize=11.5, spaceBefore=7, spaceAfter=2,
    )
    guide_body = ParagraphStyle(
        "GuideBody", parent=s["body"], fontSize=9.5, leading=12.5,
    )

    # ---------- Header ----------
    logo = _logo_flowable()
    if logo:
        story.append(logo)
    else:
        story.append(Paragraph(
            "<b>BURN BOOT CAMP</b>",
            ParagraphStyle("LogoFallback", fontSize=15, textColor=BRAND_BLUE, spaceAfter=2),
        ))
    story.append(Spacer(1, 8))
    story.append(Paragraph("Client Nutrition Report", s["title"]))

    # Plan date (from profile if set, else today) and computed review date
    plan_date = _parse_date(profile.plan_date, datetime.date.today())

    meta = f"Plan date {plan_date.strftime('%B %d, %Y')}"
    if trainer_name.strip():
        meta += f"  •  Prepared by {esc(trainer_name.strip())}"
    review_weeks = max(0, int(getattr(profile, "review_weeks", 0) or 0))
    if review_weeks:
        review_date = plan_date + datetime.timedelta(weeks=review_weeks)
        meta += f"  •  Review by {review_date.strftime('%B %d, %Y')}"
    story.append(Paragraph(meta, s["subtitle"]))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=2.5, color=BRAND_BLUE, spaceAfter=10))

    # ---------- Client details ----------
    story.append(Paragraph("Client Profile", s["heading"]))

    if pregnant:
        goal_line = "Healthy pregnancy — maintenance plus trimester needs"
        if profile.pre_pregnancy_weight_lbs:
            weight_line = (f"{profile.weight_lbs:g} lbs now  ·  "
                           f"{profile.pre_pregnancy_weight_lbs:g} lbs before pregnancy")
        else:
            weight_line = f"{profile.weight_lbs:g} lbs"
    else:
        goal_line = profile.primary_goal
        if profile.primary_goal == "Fat Loss" and profile.fat_loss_type:
            goal_line += f" — {profile.fat_loss_type} intensity"
        weight_line = f"{profile.weight_lbs:g} lbs → goal {profile.goal_weight_lbs:g} lbs"

    rows = [
        ("Name", esc(profile.client_name) if profile.client_name else "—"),
        ("Age / Gender", f"{profile.age} · {esc(profile.gender)}"),
        ("Height", profile.height_display),
        ("Weight", weight_line),
        ("Activity", esc(profile.activity_level)),
    ]
    if profile.life_stage_display:
        rows.append(("Life Stage", esc(profile.life_stage_display)))
    rows.append(("Primary Goal", esc(goal_line)))
    if pregnant and plan.gain_range:
        rows.append(("Recommended Gain",
                     f"{plan.gain_range[0]}–{plan.gain_range[1]} lbs total across the pregnancy"))
    if plan.timeframe and not plan.floor_applied:
        months, days, weeks = plan.timeframe
        rows.append(("Est. Timeframe", f"~{months} months, {days} days ({weeks:g} weeks)"))
    if progress and progress["has_distinct_first"]:
        first = progress["first"]
        first_date = _parse_date(first["date"], plan_date)
        total = progress["total_change"]
        total_txt = "no change" if abs(total) < 0.05 else f"{total:+.1f} lbs"
        rows.append(("Since You Started",
                     f"{first['weight_lbs']:g} lbs on {first_date.strftime('%b %d, %Y')} → "
                     f"{profile.weight_lbs:g} lbs today ({total_txt})"))
    if previous and previous.get("weight_lbs"):
        prev_w = float(previous["weight_lbs"])
        prev_date = _parse_date(previous.get("date"), plan_date)
        change = profile.weight_lbs - prev_w
        change_txt = "no change" if abs(change) < 0.05 else f"{change:+.1f} lbs"
        rows.append(("Since Last Plan",
                     f"{prev_w:g} lbs on {prev_date.strftime('%b %d, %Y')} → "
                     f"{profile.weight_lbs:g} lbs today ({change_txt})"))
    story.append(_info_table(rows, s))

    # ---------- Energy ----------
    story.append(Paragraph("Daily Energy Targets", s["heading"]))
    cards = [("BMR", f"{plan.bmr:.0f}"), ("Est. TDEE", f"{plan.tdee}")]
    if pregnant:
        cards.append((f"{trimester_label} Trimester", f"+{plan.life_stage_add}"))
    elif nursing:
        cards.append(("Nursing", f"+{plan.life_stage_add}"))
    cards.append(("Daily Target", f"{plan.target_calories}"))
    story.append(_metric_row(cards, s))

    delta = plan.daily_calorie_delta
    energy_note = ""
    if pregnant:
        if plan.life_stage_add:
            energy_note = (f"Your maintenance needs ({plan.tdee:,}) plus "
                           f"<b>{plan.life_stage_add} calories</b> for the "
                           f"{trimester_label} trimester.")
        else:
            energy_note = ("1st trimester: no additional calories are needed yet, so your "
                           "target matches your maintenance needs.")
    elif nursing:
        if delta != 0:
            word = "below" if delta < 0 else "above"
            energy_note = (
                f"That is <b>{abs(delta):,} calories per day {word}</b> your full daily "
                f"needs of {plan.maintenance_calories:,} (TDEE plus {plan.life_stage_add} "
                f"for nursing) — about <b>{abs(delta) * 7:,} calories per week</b> "
                f"(~{abs(delta) * 7 / 3500:.2f} lbs of theoretical tissue change per week).")
        else:
            energy_note = (f"Your maintenance needs ({plan.tdee:,}) plus "
                           f"<b>{plan.life_stage_add} calories</b> for milk production.")
        if plan.floor_applied:
            energy_note += (f" Held at the {NURSING_MIN_CALORIES:,}-calorie nursing "
                            f"minimum to protect milk supply.")
    elif delta != 0:
        word = "below" if delta < 0 else "above"
        energy_note = (
            f"That is <b>{abs(delta):,} calories per day {word}</b> the estimated "
            f"expenditure — about <b>{abs(delta) * 7:,} calories per week</b> "
            f"(~{abs(delta) * 7 / 3500:.2f} lbs of theoretical tissue change per week).")
    if energy_note:
        story.append(Spacer(1, 5))
        story.append(Paragraph(energy_note, s["small"]))

    # ---------- Macros ----------
    macro_block = [
        Paragraph("Macronutrient Targets", s["heading"]),
        _metric_row([
            ("Protein", f"{plan.protein_g}g"),
            ("Fat", f"{plan.fat_g:g}g"),
            ("Carbs", f"{plan.carb_g:g}g"),
        ], s, accent_last=False),
        Spacer(1, 7),
    ]
    bar = _macro_bar(plan)
    if bar:
        macro_block += [bar, Spacer(1, 4)]
    macro_block.append(Paragraph(
        f"Calories from macros: {plan.macro_calorie_total:,.0f}  •  "
        f"Protein {plan.protein_per_lb(profile.weight_lbs)}g per lb of current bodyweight",
        s["small"]))
    story.append(KeepTogether(macro_block))

    # ---------- Hydration & fiber ----------
    story.append(Spacer(1, 8))
    story.append(_callout(
        f"<b>Water:</b> aim for about <b>{plan.water_oz} oz</b> "
        f"(~{plan.water_cups} cups) a day.&nbsp;&nbsp;"
        f"<b>Fiber:</b> aim for about <b>{plan.fiber_g} g</b> a day. "
        f"Both support digestion, appetite control, and training performance.", s))

    # ---------- Reasoning ----------
    story.append(KeepTogether([
        Paragraph("Why These Numbers", s["heading"]),
        Paragraph(build_why_text(profile, plan), s["body"]),
    ]))

    # ---------- Pregnancy / nursing explanation ----------
    stage_text = build_life_stage_text(profile, plan)
    if stage_text:
        para_style = ParagraphStyle("Stage", parent=s["body"], fontSize=9.5,
                                    leading=13, spaceAfter=4)
        block = [Paragraph(stage_text["title"], s["heading"])]
        block += [Paragraph(text, para_style) for text in stage_text["paragraphs"]]
        block += [Spacer(1, 2),
                  _callout(f"<i>{stage_text['provider_note']}</i>", s)]
        story.append(KeepTogether(block))

    # ---------- What this looks like on a plate ----------
    plate_heading = Paragraph("What This Looks Like on a Plate", s["heading"])
    if not plan.has_valid_macros:
        story.append(KeepTogether([plate_heading, Paragraph(
            "The current calorie target is fully accounted for by protein and fat, which "
            "leaves no room for a carbohydrate allowance. Your coach will adjust the "
            "target or the fat/carb balance before this section applies.", s["body"])]))
    else:
        meals = max(1, int(getattr(profile, "meals_per_day", 3) or 3))
        pm = plan.per_meal(meals)
        plate_block = [plate_heading, Paragraph(
            f"Split evenly across <b>{meals} meals</b>, each meal lands near "
            f"<b>{pm['calories']:,} cal</b> — {pm['protein_g']}g protein, "
            f"{pm['fat_g']}g fat, {pm['carb_g']}g carbs. Real meals vary; this is a "
            f"reference point, not a rule.", s["body"])]

        if show_food_anchors:
            plate_block += [
                Spacer(1, 5),
                _anchor_table(plan, s),
                Spacer(1, 3),
                Paragraph(
                    "Each column is one way to hit that macro for the whole day using a "
                    "single food. Mix and match in practice — these are yardsticks, not "
                    "meal plans.", s["small"]),
            ]
        story.append(KeepTogether(plate_block))

        if show_sample_day:
            sd = _sample_day_table(plan, meals, s)
            if sd:
                story.append(Spacer(1, 6))
                story.append(KeepTogether([
                    Paragraph("A Sample Day", s["heading"]),
                    Paragraph(
                        "One way the day could come together. Swap foods freely — the goal "
                        "is to land near the daily totals, not to copy this exactly.",
                        s["small"]),
                    Spacer(1, 4),
                    sd,
                ]))

    # ---------- Trainer notes (compact, bounded) ----------
    if profile.client_notes.strip():
        story.append(Spacer(1, 8))
        note = esc(profile.client_notes).replace("\n", "<br/>")
        story.append(_callout(f"<b>Coach notes:</b> {note}", s))

    # ---------- Member guide ----------
    if include_member_guide:
        first = True
        for heading, text in MEMBER_GUIDE:
            entry = [Paragraph(heading, guide_heading), Paragraph(text, guide_body)]
            if first:
                # Keep the section title attached to its first entry.
                entry.insert(0, Paragraph("Understanding Your Plan", s["heading"]))
                first = False
            story.append(KeepTogether(entry))

    # ---------- Progress chart (returning clients with enough weigh-ins) ----------
    # Sits beside the check-in tracker near the end: where they have been,
    # then where they log what comes next. The first page stays the same for
    # every client. Left out during pregnancy, when the scale is not the goal.
    if progress and progress["show_chart"] and not pregnant:
        story.append(KeepTogether([
            Paragraph("Your Progress", s["heading"]),
            Paragraph(_progress_sentence(progress), guide_body),
            Spacer(1, 4),
            _weight_chart(progress["series"], progress["goal_weight"]),
        ]))

    # ---------- Tracker ----------
    closing = []
    if show_tracker:
        closing.extend([
            Paragraph("Weekly Check-In", s["heading"]),
            Paragraph(
                "Same day, same conditions each week — first thing in the morning, "
                "after using the bathroom, before eating or drinking. One weekly "
                "number tells you more than daily ups and downs.", guide_body),
            Spacer(1, 5),
            _tracker_table(plan_date, s),
        ])

    # ---------- Contact / hand-off ----------
    contact_bits = []
    if trainer_name.strip():
        contact_bits.append(f"<b>{esc(trainer_name.strip())}</b>")
    if trainer_email.strip():
        contact_bits.append(esc(trainer_email.strip()))
    if gym_location.strip():
        contact_bits.append(esc(gym_location.strip()))
    contact_line = "  •  ".join(contact_bits) if contact_bits else "Your Burn coach"

    if review_weeks:
        review_date = plan_date + datetime.timedelta(weeks=review_weeks)
        wk_phrase = "1 week" if review_weeks == 1 else f"{review_weeks} weeks"
        step = (f"Let's check in around <b>{review_date.strftime('%B %d, %Y')}</b> "
                f"(about {wk_phrase} out) to review your numbers and adjust.")
    else:
        step = ("Bring your check-in numbers to your next session and we'll review "
                "and adjust together.")
    if pregnant:
        if (plan.trimester or 0) < 3:
            step += " We will also update your targets when you reach your next trimester."
        else:
            step += (" After your baby arrives we will rebuild your plan, including a "
                     "nursing adjustment if you breastfeed.")

    # The check-in tracker, next step and disclaimer close the report as one
    # block, so the last page can never hold just a line or two on its own.
    story.append(KeepTogether(closing + [
        Paragraph("Your Next Step", s["heading"]),
        _callout(f"{step}<br/>{contact_line}", s, strong=True),
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.75, color=BORDER_GREY, spaceAfter=4),
        Paragraph(f"<i>{disclaimer_text(plan)}</i>", s["small"]),
    ]))

    doc.build(story, onFirstPage=_page_furniture, onLaterPages=_page_furniture)
    buffer.seek(0)
    return buffer
