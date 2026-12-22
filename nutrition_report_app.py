"""
Burn Boot Camp — Client Nutrition Report
=======================================
Streamlit front end.

Run:  streamlit run nutrition_report_app.py

Layers:
    nutrition_core.py  -> formulas & data models (no UI)
    pdf_report.py      -> branded PDF output + shared client-facing wording
    client_file.py     -> saved client file (profile + plan history)
    batch.py           -> CSV in, ZIP of PDFs out
    this file          -> UI only

Page flow, top to bottom:
    1. Client            who she/he is
    2. Life stage        pregnant / nursing branch (female clients only)
    3. Goal & activity   locked to maintenance during pregnancy
    4. Daily targets     the four numbers that matter, then detail in tabs
    5. Export & share
"""

from __future__ import annotations

import datetime
import html
import json
from pathlib import Path

import streamlit as st

from client_file import (
    build_client_file, compare_snapshots, parse_client_file,
    plan_snapshot, previous_snapshot, progress_summary,
)
from nutrition_core import (
    ACTIVITY_MULTIPLIERS, FAT_LOSS_INTENSITIES, GAIN_GOALS, GENDERS, GOALS,
    LIFE_STAGE_NONE, LIFE_STAGE_NURSING, LIFE_STAGE_PREGNANT, LOSS_GOALS,
    PREGNANCY_GOAL, PROTEIN_OVERRIDE_MAX_G,
    PROTEIN_OVERRIDE_MIN_G, PROTEIN_RULES, TRIMESTER_LABELS,
    ClientProfile, build_plan, life_stage_gate, minimum_protein_g, validate_profile,
)
from pdf_report import (
    build_life_stage_text, build_why_text, disclaimer_text, generate_pdf,
)

APP_DIR = Path(__file__).resolve().parent
LOGO_PATH = APP_DIR / "burn_boot_camp_logo.png"
BASECAMP_URL = "https://3.basecamp.com/5658951/buckets/39259287/message_boards/7850300503"

# ---- Official Burn Boot Camp palette (blue sampled directly from the logo) ----
BRAND_BLUE = "#00B2E2"   # primary brand blue
BLUE_DARK = "#0095C0"    # hover / pressed
BLUE_TINT = "#E8F8FD"    # pale fill
BLUE_LINE = "#BEE9F7"    # light borders
INK = "#0A3D55"          # dark text (11.6:1 contrast on white)
INK_SOFT = "#4A6472"     # secondary text (6.3:1 on white)
WHITE = "#FFFFFF"

ACTIVITY_OPTIONS = list(ACTIVITY_MULTIPLIERS.keys())
MEAL_OPTIONS = [3, 4, 5]
REVIEW_OPTIONS = [0, 1, 2, 3, 4, 6, 8]

# Life-stage radio labels <-> stored values
LIFE_NONE_LABEL = "Not pregnant or nursing"
LIFE_OPTIONS = [LIFE_NONE_LABEL, LIFE_STAGE_PREGNANT, LIFE_STAGE_NURSING]
CLEARANCE_LABEL = ("Her healthcare provider has cleared her for a nutrition and "
                   "exercise program")

# Goals where a goal weight actually drives the plan
GOAL_WEIGHT_GOALS = LOSS_GOALS | GAIN_GOALS

st.set_page_config(
    page_title="Client Nutrition Report | Burn Boot Camp",
    page_icon="💪",
    layout="centered",
    initial_sidebar_state="auto",
)

st.markdown(f"""
<style>
    /* ---------- Base surfaces: white-dominant ---------- */
    .stApp {{ background: {WHITE}; color: {INK}; }}
    .block-container {{ padding-top: 2.0rem; padding-bottom: 3rem; max-width: 900px; }}

    section[data-testid="stSidebar"] {{
        background: {WHITE};
        border-right: 1px solid {BLUE_LINE};
    }}

    /* ---------- Force readable text everywhere ----------
       .streamlit/config.toml pins the light theme; these rules are a fallback
       so labels can never render light-on-white if that file is missing. */
    .stApp, .stApp p, .stApp li, .stApp label, .stApp span,
    .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6,
    .stMarkdown, .stMarkdown p, .stMarkdown li,
    div[data-testid="stWidgetLabel"] p,
    div[data-testid="stWidgetLabel"] label,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] span,
    section[data-testid="stSidebar"] h1, section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3 {{
        color: {INK};
    }}
    input, textarea {{ color: {INK} !important; }}
    input::placeholder, textarea::placeholder {{
        color: #516A77 !important; opacity: 1;
    }}
    /* Captions: Streamlit fades them to 60% opacity, which drops below the
       4.5:1 contrast minimum. Keep them full strength in the softer ink. */
    div[data-testid="stCaptionContainer"] {{ opacity: 1 !important; }}
    .stCaption, .stCaption p,
    div[data-testid="stCaptionContainer"],
    div[data-testid="stCaptionContainer"] p,
    small, .stApp small {{
        color: {INK_SOFT} !important;
    }}
    div[data-testid="stCaptionContainer"] strong {{ color: {INK} !important; }}
    div[data-testid="stRadio"] label, div[data-testid="stRadio"] label p,
    div[data-testid="stCheckbox"] label, div[data-testid="stCheckbox"] label p,
    div[data-testid="stFileUploader"] label,
    div[data-testid="stFileUploaderDropzone"] span,
    div[data-testid="stFileUploaderDropzone"] div {{
        color: {INK} !important;
    }}
    div[data-testid="stExpander"] summary,
    div[data-testid="stExpander"] summary p {{
        color: {INK} !important;
    }}

    /* ---------- Typography ---------- */
    .bbc-title {{
        font-size: 2.2rem; font-weight: 800; color: {INK} !important;
        letter-spacing: -0.02em; margin: 0.1rem 0 0.15rem 0; line-height: 1.12;
    }}
    .bbc-sub {{ font-size: 1.0rem; color: {INK_SOFT} !important; margin-bottom: 0.6rem; }}

    /* Section label: quiet rule with a short brand-blue accent */
    .section-header {{
        position: relative; font-size: 1.05rem; font-weight: 700;
        color: {INK} !important; margin: 1.9rem 0 0.8rem 0; padding-bottom: 0.45rem;
        border-bottom: 1px solid {BLUE_LINE};
    }}
    .section-header::after {{
        content: ""; position: absolute; left: 0; bottom: -2px;
        width: 46px; height: 3px; border-radius: 2px; background: {BRAND_BLUE};
    }}
    .section-header.major {{ font-size: 1.35rem; margin-top: 2.4rem; }}
    .section-header .hint {{
        font-size: 0.82rem; font-weight: 500; color: {INK_SOFT} !important;
        margin-left: 0.5rem;
    }}
    h3, .stMarkdown h3 {{ color: {INK}; }}

    /* ---------- Buttons ---------- */
    .stButton>button, .stDownloadButton>button, .stLinkButton>a {{
        border-radius: 8px; font-weight: 600;
    }}
    .stDownloadButton>button[kind="primary"],
    .stButton>button[kind="primary"] {{
        background-color: {INK}; color: {WHITE}; border: 1px solid {INK};
    }}
    .stDownloadButton>button[kind="primary"] p,
    .stButton>button[kind="primary"] p {{ color: {WHITE} !important; }}
    .stDownloadButton>button[kind="primary"]:hover,
    .stButton>button[kind="primary"]:hover {{
        background-color: #0F5273; border-color: #0F5273; color: {WHITE};
    }}
    .stButton>button[kind="secondary"],
    .stDownloadButton>button[kind="secondary"] {{
        background-color: {WHITE}; color: {INK}; border: 1.5px solid {BLUE_LINE};
    }}
    .stButton>button[kind="secondary"]:hover,
    .stDownloadButton>button[kind="secondary"]:hover {{
        border-color: {BRAND_BLUE}; color: {INK}; background-color: {BLUE_TINT};
    }}
    .stLinkButton>a {{
        background-color: {WHITE} !important; color: {INK} !important;
        border: 1.5px solid {BLUE_LINE} !important;
    }}
    .stLinkButton>a:hover {{
        border-color: {BRAND_BLUE} !important; background-color: {BLUE_TINT} !important;
    }}
    .bbc-print-btn {{
        width: 100%; min-height: 40px; border-radius: 8px; cursor: pointer;
        font: inherit; font-size: 14px; font-weight: 400; color: {INK};
        background: {WHITE}; border: 1px solid {BLUE_LINE}; padding: 0.25rem 0.75rem;
    }}
    .bbc-print-btn:hover {{ border-color: {BRAND_BLUE}; background: {BLUE_TINT}; }}
    .bbc-print-btn:focus-visible {{ outline: 2px solid {BRAND_BLUE}; outline-offset: 2px; }}

    /* ---------- Headline numbers ---------- */
    .bbc-hero {{
        display: grid; grid-template-columns: 1.25fr 1fr 1fr 1fr;
        gap: 0.7rem; margin: 0.2rem 0 0.7rem 0;
    }}
    .bbc-stat {{
        background: {WHITE}; border: 1.5px solid {BLUE_LINE};
        border-top: 4px solid {BLUE_LINE}; border-radius: 12px;
        padding: 0.8rem 1rem 0.75rem 1rem; min-width: 0;
    }}
    .bbc-stat .lbl {{
        font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em;
        text-transform: uppercase; color: {INK_SOFT};
    }}
    .bbc-stat .val {{
        font-size: 1.95rem; font-weight: 800; color: {INK};
        line-height: 1.15; letter-spacing: -0.01em; margin-top: 0.1rem;
    }}
    .bbc-stat .val .unit {{ font-size: 1.05rem; font-weight: 700; color: {INK}; margin-left: 1px; }}
    .bbc-stat .sub {{ font-size: 0.8rem; color: {INK_SOFT}; margin-top: 0.15rem; }}
    .bbc-stat.accent {{ background: {INK}; border-color: {INK}; }}
    .bbc-stat.accent .lbl {{ color: {BLUE_LINE}; }}
    .bbc-stat.accent .val, .bbc-stat.accent .val .unit {{ color: {WHITE}; }}
    .bbc-stat.accent .sub {{ color: #D9F2FB; }}
    .bbc-stat.protein {{ border-top-color: {INK}; }}
    .bbc-stat.fat {{ border-top-color: {BRAND_BLUE}; }}
    .bbc-stat.carb {{ border-top-color: #8FDBF2; }}
    .bbc-stat.bad .val {{ color: #B42318; }}
    @media (max-width: 640px) {{
        .bbc-hero {{ grid-template-columns: 1fr 1fr; }}
        .block-container {{ padding-top: 3.4rem; }}
        .bbc-title {{ font-size: 1.75rem; }}
        .st-key-header_logo {{ display: none; }}   /* the sidebar already shows it */
        [data-testid="stTabs"] [role="tablist"] {{ gap: 0.7rem !important; }}
        [data-testid="stTab"] p {{ font-size: 0.84rem !important; }}
    }}

    .macro-bar {{
        display: flex; width: 100%; height: 30px; border-radius: 7px;
        overflow: hidden; margin: 0.1rem 0 0.75rem 0;
        font-size: 0.76rem; font-weight: 700; border: 1px solid {BLUE_LINE};
    }}
    .macro-seg {{
        display: flex; align-items: center; justify-content: center;
        white-space: nowrap; overflow: hidden;
    }}

    /* Supporting facts, kept quiet */
    .bbc-chips {{ display: flex; flex-wrap: wrap; gap: 0.4rem; margin: 0 0 0.9rem 0; }}
    .bbc-chip {{
        font-size: 0.8rem; padding: 0.24rem 0.7rem; border-radius: 999px;
        background: {BLUE_TINT}; border: 1px solid {BLUE_LINE}; color: {INK};
        white-space: nowrap;
    }}
    .bbc-chip .k {{ color: {INK_SOFT}; margin-right: 0.3rem; }}
    .bbc-chip .v {{ color: {INK}; font-weight: 700; }}

    /* ---------- Cards & notes ---------- */
    .bbc-card {{
        background: {BLUE_TINT}; border: 1px solid {BLUE_LINE};
        border-left: 4px solid {BRAND_BLUE}; border-radius: 8px;
        padding: 0.8rem 1rem; font-size: 0.93rem; margin: 0.5rem 0 0.2rem 0;
    }}
    .bbc-card, .bbc-card p, .bbc-card strong {{ color: {INK} !important; }}
    .bbc-prose p {{ font-size: 0.92rem; line-height: 1.55; margin: 0 0 0.6rem 0; color: {INK}; }}
    .bbc-prose p b {{ color: {INK}; }}
    .bbc-prose p.note {{
        font-size: 0.82rem; color: {INK_SOFT} !important; font-style: italic;
        border-top: 1px solid {BLUE_LINE}; padding-top: 0.6rem; margin: 0.2rem 0 0 0;
    }}
    .bbc-gate {{
        border: 1.5px dashed {BLUE_LINE}; border-radius: 12px; background: #FAFDFF;
        padding: 1.4rem 1.2rem; text-align: center; margin-top: 1.8rem;
        color: {INK}; font-size: 0.97rem;
    }}
    .bbc-gate .t {{ font-weight: 700; font-size: 1.05rem; margin-bottom: 0.25rem; color: {INK}; }}
    .bbc-gate .d {{ color: {INK_SOFT}; }}
    .disclaimer {{
        font-size: 0.8rem; color: {INK_SOFT} !important; font-style: italic;
        border-top: 1px solid {BLUE_LINE}; padding-top: 0.8rem; margin-top: 2.2rem;
    }}
    .disclaimer strong {{ color: {INK_SOFT} !important; }}
    .bbc-table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; margin: 0.3rem 0 0.4rem 0; }}
    .bbc-table th {{
        text-align: left; font-size: 0.72rem; letter-spacing: 0.05em; text-transform: uppercase;
        color: {INK_SOFT}; font-weight: 700; padding: 0.35rem 0.6rem;
        border-bottom: 1.5px solid {BLUE_LINE};
    }}
    .bbc-table td {{ padding: 0.45rem 0.6rem; border-bottom: 1px solid #E3F4FA; color: {INK}; }}
    .bbc-table td.num, .bbc-table th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .bbc-table td .idea {{ color: {INK_SOFT}; }}
    .bbc-table th, .bbc-table td {{
        border-left: none !important; border-right: none !important; border-top: none !important;
    }}
    .bbc-table tr:last-child td {{ border-bottom: none; }}

    /* ---------- Metric cards (Progress tab) ---------- */
    div[data-testid="stMetric"] {{
        background: {WHITE}; border: 1.5px solid {BLUE_LINE};
        border-radius: 10px; padding: 0.7rem 0.9rem;
    }}
    div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] p {{
        font-size: 1.35rem !important; font-weight: 700; color: {INK};
    }}
    div[data-testid="stMetricLabel"] p {{
        font-size: 0.72rem !important; font-weight: 700; text-transform: uppercase;
        letter-spacing: 0.05em; color: {INK_SOFT} !important;
    }}
    div[data-testid="stMetricDelta"] p {{ font-size: 0.85rem !important; }}
    div[data-testid="stMetricDelta"] svg {{ display: none; }}
    div[data-testid="stMetricDelta"],
    div[data-testid="stMetricDelta"] * {{
        background: transparent !important; color: {INK_SOFT} !important; font-weight: 600;
    }}

    /* ---------- Progress tab ---------- */
    .bbc-aside {{ color: {INK_SOFT}; font-size: 0.88rem; margin-left: 0.7rem; }}
    .st-key-weight_chart {{ margin-top: 0.5rem; }}
    .bbc-scroll {{ overflow-x: auto; }}
    .bbc-scroll td:first-child {{ white-space: nowrap; }}
    @media (max-width: 640px) {{
        /* Phones: headline tiles sit two to a row instead of one long stack. */
        :is(.st-key-progress_tiles, .st-key-goal_tiles, .st-key-preg_tiles)
        [data-testid="stHorizontalBlock"] {{
            flex-wrap: wrap; gap: 0.6rem;
        }}
        :is(.st-key-progress_tiles, .st-key-goal_tiles, .st-key-preg_tiles)
        [data-testid="stColumn"] {{
            flex: 1 1 calc(50% - 0.3rem) !important;
            min-width: calc(50% - 0.3rem) !important; width: auto !important;
        }}
        .bbc-aside {{ display: block; margin-left: 0; }}
    }}

    /* ---------- Sliders ---------- */
    /* The value above the thumb is drawn in brand blue (2.5:1 on white). */
    [data-testid="stSliderThumbValue"] {{ color: {INK} !important; font-weight: 600; }}
    /* On the balance slider the raw 0-100 position means nothing to a trainer;
       the caption underneath states the resulting fat percentage instead. */
    .st-key-balance_slider [data-testid="stSliderThumbValue"] {{ display: none; }}
    .bbc-ends {{
        display: flex; justify-content: space-between; font-size: 0.85rem;
        color: {INK_SOFT}; margin: 0.1rem 0 -0.6rem 0;
    }}
    .bbc-ends span {{ color: {INK_SOFT}; }}

    /* ---------- Tabs ---------- */
    [data-testid="stTabs"] [role="tablist"] {{ gap: 1.4rem; }}
    [data-testid="stTab"] p {{
        font-weight: 600; font-size: 0.97rem; color: {INK_SOFT} !important;
    }}
    [data-testid="stTab"][aria-selected="true"] p {{ color: {INK} !important; }}
    [data-testid="stTabs"] [role="tabpanel"] {{ padding-top: 0.6rem; }}
    [data-testid="stTabs"] [role="tabpanel"] [data-testid="stMarkdownContainer"] p {{
        font-size: 0.95rem;
    }}

    /* ---------- Alerts: same quiet type size as the rest of the page ---------- */
    [data-testid="stAlert"] p, [data-testid="stAlert"] li {{
        font-size: 0.92rem; line-height: 1.5;
    }}

    hr {{ border-color: {BLUE_LINE}; }}

    /* ---------- Print ---------- */
    @media print {{
        section[data-testid="stSidebar"], [data-testid="stToolbar"], header,
        .stButton, .stDownloadButton, .stLinkButton, .bbc-print-btn, .no-print,
        [data-testid="stFileUploader"] {{ display: none !important; }}
        .block-container {{ max-width: 100% !important; padding-top: 0 !important; }}
        .bbc-stat {{ break-inside: avoid; }}
    }}
</style>
""", unsafe_allow_html=True)


# ============================================================
#  STATE
# ============================================================

# Client inputs. Everything here is cleared by "Start a new client".
CLIENT_DEFAULTS = {
    "in_client_name": "",
    "in_age": 30,
    "in_gender": "Male",
    "in_feet": 5,
    "in_inches": 8,
    "in_weight_lbs": 180.0,
    "in_goal_weight_lbs": 160.0,
    "in_activity_level": ACTIVITY_OPTIONS[2],
    "in_primary_goal": "Fat Loss",
    "in_fat_loss_type": "Moderate",
    "in_client_notes": "",
    "in_life_stage": LIFE_NONE_LABEL,
    "in_cleared_pregnant": False,
    "in_cleared_nursing": False,
    "in_protein_override_on": False,
    "meals_per_day": 3,
    "review_weeks": 3,
    "fat_carb_slider": 50,
}
# Client keys with no standing default (seeded only when relevant).
CLIENT_OPTIONAL_KEYS = ["in_trimester", "in_pre_pregnancy_weight", "in_protein_override_g"]
# Other per-client session data.
CLIENT_SESSION_KEYS = ["client_history", "_loaded_token", "_loaded_summary",
                       "_pdf_fingerprint", "_pdf_bytes", "_life_stage_seen"]

# Trainer details live in the page URL so a bookmark remembers them.
TRAINER_PARAMS = {"trainer_name": "trainer", "trainer_email": "email", "gym_location": "gym"}

if "_initialized" not in st.session_state:
    st.session_state["_initialized"] = True
    st.session_state["_uploader_nonce"] = 0
    for _key, _param in TRAINER_PARAMS.items():
        st.session_state[_key] = str(st.query_params.get(_param, ""))[:120]

# Streamlit forgets a widget's value on any run where that widget is not
# drawn. Several of ours are skipped whenever the page stops early (missing
# trimester, unconfirmed clearance, a validation error) or are hidden by the
# chosen goal. Re-assigning their values at the top of every run keeps them
# alive, so the fat/carb balance, meals, review date, protein override and goal
# settings survive those moments instead of silently resetting.
KEEP_ALIVE_KEYS = [
    "fat_carb_slider", "meals_per_day", "review_weeks",
    "in_protein_override_on", "in_protein_override_g",
    "in_primary_goal", "in_fat_loss_type", "in_goal_weight_lbs",
]
for _key in KEEP_ALIVE_KEYS:
    if _key in st.session_state:
        try:
            st.session_state[_key] = st.session_state[_key]
        except KeyError:
            st.session_state.pop(_key, None)

for _key, _default in CLIENT_DEFAULTS.items():
    st.session_state.setdefault(_key, _default)

# A manual protein number only exists while the override is switched on.
if not st.session_state.get("in_protein_override_on"):
    st.session_state.pop("in_protein_override_g", None)

# Life stage only applies to female clients, and its details never carry over:
# whenever the choice changes, the trimester, pre-pregnancy weight and provider
# clearance are cleared so they must be entered and confirmed afresh. This is
# done explicitly rather than left to Streamlit's own widget clean-up, which
# does not run on a page that stopped early.
if st.session_state.get("in_gender") != "Female":
    st.session_state["in_life_stage"] = LIFE_NONE_LABEL
_stage_now = st.session_state["in_life_stage"]
if st.session_state.get("_life_stage_seen") != _stage_now:
    for _key in ("in_trimester", "in_pre_pregnancy_weight"):
        st.session_state.pop(_key, None)
    st.session_state["in_cleared_pregnant"] = False
    st.session_state["in_cleared_nursing"] = False
    st.session_state["_life_stage_seen"] = _stage_now


def start_new_client() -> None:
    """Clear the client, keep the trainer's own settings."""
    for key in list(CLIENT_DEFAULTS) + CLIENT_OPTIONAL_KEYS + CLIENT_SESSION_KEYS:
        st.session_state.pop(key, None)
    # A fresh key gives the file uploader a clean slate.
    st.session_state["_uploader_nonce"] = st.session_state.get("_uploader_nonce", 0) + 1


def _clamp(value, low, high, fallback):
    try:
        return max(low, min(high, type(fallback)(value)))
    except (TypeError, ValueError):
        return fallback


def apply_profile_to_widgets(profile: ClientProfile) -> None:
    """Push a loaded profile into the live input widgets.

    Every value is checked against what its widget accepts, so a hand-edited
    file can never put a widget into an invalid state.
    """
    ss = st.session_state
    ss["in_client_name"] = str(profile.client_name or "")
    ss["in_age"] = _clamp(profile.age, 16, 90, 30)
    ss["in_gender"] = profile.gender if profile.gender in GENDERS else "Male"
    ss["in_feet"] = _clamp(profile.feet, 4, 7, 5)
    ss["in_inches"] = _clamp(profile.inches, 0, 11, 8)
    ss["in_weight_lbs"] = _clamp(profile.weight_lbs, 80.0, 500.0, 180.0)
    ss["in_goal_weight_lbs"] = _clamp(profile.goal_weight_lbs, 80.0, 500.0, 160.0)
    ss["in_activity_level"] = (profile.activity_level
                               if profile.activity_level in ACTIVITY_OPTIONS
                               else ACTIVITY_OPTIONS[2])
    ss["in_primary_goal"] = profile.primary_goal if profile.primary_goal in GOALS else "Fat Loss"
    ss["in_fat_loss_type"] = (profile.fat_loss_type
                              if profile.fat_loss_type in FAT_LOSS_INTENSITIES else "Moderate")
    ss["in_client_notes"] = str(profile.client_notes or "")
    ss["meals_per_day"] = profile.meals_per_day if profile.meals_per_day in MEAL_OPTIONS else 3
    ss["review_weeks"] = profile.review_weeks if profile.review_weeks in REVIEW_OPTIONS else 3
    ss["fat_carb_slider"] = int(round(_clamp(profile.fat_carb_balance, 0, 100, 50) / 5) * 5)

    # Life stage: only what applies to this client is restored.
    stage = profile.effective_life_stage
    ss["in_life_stage"] = stage if stage != LIFE_STAGE_NONE else LIFE_NONE_LABEL
    ss["_life_stage_seen"] = ss["in_life_stage"]   # loaded details are kept, not reset
    ss["in_cleared_pregnant"] = bool(stage == LIFE_STAGE_PREGNANT and profile.provider_cleared)
    ss["in_cleared_nursing"] = bool(stage == LIFE_STAGE_NURSING and profile.provider_cleared)
    for key in ("in_trimester", "in_pre_pregnancy_weight"):
        ss.pop(key, None)
    if stage == LIFE_STAGE_PREGNANT:
        if profile.trimester in TRIMESTER_LABELS:
            ss["in_trimester"] = profile.trimester
        if profile.pre_pregnancy_weight_lbs:
            ss["in_pre_pregnancy_weight"] = _clamp(
                profile.pre_pregnancy_weight_lbs, 80.0, 500.0, 150.0)

    # Protein override
    ss.pop("in_protein_override_g", None)
    ss["in_protein_override_on"] = bool(profile.protein_override_g)
    if profile.protein_override_g:
        ss["in_protein_override_g"] = _clamp(
            profile.protein_override_g, PROTEIN_OVERRIDE_MIN_G, PROTEIN_OVERRIDE_MAX_G, 150)


def section(title: str, hint: str = "", major: bool = False) -> None:
    hint_html = f'<span class="hint">{html.escape(hint)}</span>' if hint else ""
    cls = "section-header major" if major else "section-header"
    st.markdown(f'<div class="{cls}">{html.escape(title)}{hint_html}</div>',
                unsafe_allow_html=True)


def card(text: str) -> None:
    st.markdown(f'<div class="bbc-card">{text}</div>', unsafe_allow_html=True)


def signed(value: float, unit: str = "", decimals: int = 1) -> str:
    """A change with a real minus sign: -2.5 -> '−2.5 lbs'; 0 -> 'No change'."""
    if round(value, decimals) == 0:
        return "No change"
    number = f"{abs(value):,.{decimals}f}".rstrip("0").rstrip(".") if decimals else f"{abs(value):,.0f}"
    return f"{'+' if value > 0 else '−'}{number}{(' ' + unit) if unit else ''}"


def short_date(iso: str, with_year: bool = False) -> str:
    """'Dec 08', with the year added when asked for or when it is not this year."""
    d = datetime.date.fromisoformat(iso)
    if with_year or d.year != datetime.date.today().year:
        return d.strftime("%b %d, %Y")
    return d.strftime("%b %d")


def weight_chart_spec(series: list[dict], goal_weight: float | None) -> dict:
    """Vega-Lite spec: weight over time, goal weight as a dashed reference line.

    Written as a plain spec (data inline) so it depends on nothing beyond
    Streamlit's own chart renderer.
    """
    dates = [datetime.date.fromisoformat(p["date"]) for p in series]
    weights = [float(p["weight_lbs"]) for p in series]
    last = len(series) - 1
    rows = [{
        "date": d.isoformat(),
        "weight": w,
        "when": d.strftime("%b %d, %Y"),
        "label": f"{w:g}",
        "end": i in (0, last),
        "latest": i == last,
    } for i, (d, w) in enumerate(zip(dates, weights))]

    values = weights + ([goal_weight] if goal_weight is not None else [])
    low, high = min(values), max(values)
    pad = max(2.0, (high - low) * 0.18)
    multi_year = dates[0].year != dates[-1].year

    x_axis = {
        "format": "%b '%y" if multi_year else "%b %d",
        "labelOverlap": "greedy", "grid": False, "labelPadding": 8,
        "domainColor": BLUE_LINE, "tickColor": BLUE_LINE, "labelFlush": False,
    }
    if len(series) <= 7:
        # Few weigh-ins: put a date under each one rather than at round intervals.
        x_axis["values"] = [{"year": d.year, "month": d.month, "date": d.day} for d in dates]
    else:
        x_axis["tickCount"] = 6
    x = {"field": "date", "type": "temporal", "title": None, "axis": x_axis,
         "scale": {"padding": 30}}
    y = {"field": "weight", "type": "quantitative", "title": "Weight (lbs)",
         "scale": {"domain": [low - pad, high + pad], "zero": False, "nice": False},
         "axis": {"tickCount": 5, "domain": False, "ticks": False, "labelPadding": 8,
                  "gridColor": "#E3F4FA", "titlePadding": 10}}
    points = {"values": rows}

    layers = []
    if goal_weight is not None:
        goal = {"values": [{"goal": goal_weight, "text": f"Goal {goal_weight:g} lbs"}]}
        goal_y = {"field": "goal", "type": "quantitative"}
        # Label the goal at whichever end of the line is further from it.
        at_left = abs(weights[0] - goal_weight) >= abs(weights[-1] - goal_weight)
        label_mark = {"type": "text", "baseline": "bottom", "dy": -5, "fontSize": 12,
                      "fontWeight": 600, "color": INK_SOFT}
        label_mark.update({"x": 0, "align": "left", "dx": 6} if at_left
                          else {"x": "width", "align": "right", "dx": -6})
        layers += [
            {"data": goal, "mark": {"type": "rule", "color": INK_SOFT,
                                    "strokeDash": [6, 5], "strokeWidth": 1.5},
             "encoding": {"y": goal_y}},
            {"data": goal, "mark": label_mark,
             "encoding": {"y": goal_y, "text": {"field": "text", "type": "nominal"}}},
        ]
    layers += [
        {"data": points,
         "mark": {"type": "line", "color": BRAND_BLUE, "strokeWidth": 3},
         "encoding": {"x": x, "y": y}},
        {"data": points,
         "mark": {"type": "point", "size": 95, "filled": True, "opacity": 1, "strokeWidth": 2.5},
         "encoding": {
             "x": x, "y": y,
             "fill": {"condition": {"test": "datum.latest", "value": INK}, "value": WHITE},
             "stroke": {"condition": {"test": "datum.latest", "value": INK},
                        "value": BRAND_BLUE},
             "tooltip": [{"field": "when", "type": "nominal", "title": "Date"},
                         {"field": "weight", "type": "quantitative",
                          "title": "Weight (lbs)", "format": ".1f"}],
         }},
        {"data": points, "transform": [{"filter": "datum.end"}],
         "mark": {"type": "text", "dy": -15, "fontSize": 13, "fontWeight": 700, "color": INK},
         "encoding": {"x": x, "y": y, "text": {"field": "label", "type": "nominal"}}},
    ]

    font = '"Source Sans", "Source Sans Pro", sans-serif'
    return {
        "height": 270,
        "layer": layers,
        "background": WHITE,
        "config": {
            "font": font,
            "view": {"stroke": None},
            "axis": {"labelColor": INK_SOFT, "titleColor": INK_SOFT, "labelFontSize": 12,
                     "titleFontSize": 12, "titleFontWeight": 600,
                     "labelFont": font, "titleFont": font},
        },
    }


def md(text: str) -> str:
    """Shared wording uses <b> tags; convert for Streamlit Markdown."""
    return text.replace("<b>", "**").replace("</b>", "**")


def plain(text: str) -> str:
    return text.replace("<b>", "").replace("</b>", "")


def _batch_template() -> str:
    from batch import sample_csv_template
    return sample_csv_template()


# ============================================================
#  SIDEBAR — trainer settings and report options
# ============================================================

with st.sidebar:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width="stretch")

    st.markdown("### Trainer & Gym")
    st.text_input("Trainer name", key="trainer_name", placeholder="e.g., Colby Reid, CPT")
    st.text_input("Trainer email", key="trainer_email", placeholder="colby@burnbootcamp.com")
    st.text_input("Gym location", key="gym_location",
                  placeholder="Burn Boot Camp — Sprayberry/Marietta")
    st.caption("Shown in the contact block on the report. **Bookmark this page** after "
               "filling these in and they will be remembered next time.")

    # Mirror the trainer details into the URL so a bookmark restores them.
    for _key, _param in TRAINER_PARAMS.items():
        _value = str(st.session_state.get(_key, "")).strip()
        if _value:
            st.query_params[_param] = _value
        elif _param in st.query_params:
            del st.query_params[_param]

    st.markdown("### PDF Content")
    include_guide = st.checkbox(
        "Member education guide", value=True,
        help="Plain-English guide to BMR, TDEE, and each macro.",
    )
    show_anchors = st.checkbox(
        "Food portion anchors", value=True,
        help="Shows what each macro target looks like in real food.",
    )
    show_sample_day = st.checkbox(
        "Sample day", value=True,
        help="An illustrative day split into meals with macro amounts.",
    )
    show_tracker = st.checkbox(
        "Weekly check-in tracker", value=True,
        help="A blank 4-week weigh-in grid the client fills in by hand.",
    )

    st.divider()
    with st.expander("📦 Batch mode — many clients at once"):
        st.caption("Upload a CSV with one row per client to get a ZIP of PDFs. "
                   "Column order is flexible; headers are matched by name.")
        st.download_button(
            "⬇️ Download CSV template",
            data=_batch_template(),
            file_name="nutrition_clients_template.csv",
            mime="text/csv", width="stretch",
        )
        batch_file = st.file_uploader("Client CSV", type=["csv"],
                                      key="batch_csv", label_visibility="collapsed")
        if batch_file is not None and st.button("Build all PDFs", width="stretch",
                                                type="primary"):
            with st.spinner("Generating reports…"):
                from batch import process_csv
                zip_bytes, results = process_csv(
                    batch_file.getvalue(),
                    trainer_name=st.session_state.get("trainer_name", ""),
                    trainer_email=st.session_state.get("trainer_email", ""),
                    gym_location=st.session_state.get("gym_location", ""),
                    include_member_guide=include_guide,
                    show_food_anchors=show_anchors,
                    show_sample_day=show_sample_day,
                    show_tracker=show_tracker,
                )
            st.session_state["batch_zip"] = zip_bytes
            st.session_state["batch_results"] = results
        if st.session_state.get("batch_results"):
            results = st.session_state["batch_results"]
            ok = sum(1 for r in results if r["status"] == "ok")
            st.markdown(f"**{ok} of {len(results)} rows generated.**")
            for r in results:
                icon = {"ok": "✅", "skipped": "⚠️", "error": "❌"}.get(r["status"], "•")
                st.caption(f"{icon} Row {r['row']} — {r['name']}: {r['detail']}")
            if ok and st.session_state.get("batch_zip"):
                st.download_button(
                    "⬇️ Download all PDFs (ZIP)", data=st.session_state["batch_zip"],
                    file_name="nutrition_reports.zip", mime="application/zip",
                    width="stretch", type="primary",
                )

    st.divider()
    st.caption(
        "Nothing is stored on a server. Client details live only in this browser "
        "session and in the client files you save to your own computer."
    )


# ============================================================
#  HEADER
# ============================================================

head_l, head_r = st.columns([3, 1], vertical_alignment="center")
with head_l:
    st.markdown('<div class="bbc-title">Client Nutrition Report</div>', unsafe_allow_html=True)
    st.markdown('<div class="bbc-sub">Evidence-based calorie and macronutrient planning</div>',
                unsafe_allow_html=True)
with head_r, st.container(key="header_logo"):
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width="stretch")

# ---------- Start of a session: returning client, or a clean slate ----------
top_load, top_new = st.columns([3.6, 1], vertical_alignment="top")
with top_new:
    if st.button("🧹 New client", key="new_client_top", width="stretch",
                 help="Clears the current client. Your trainer details and report "
                      "options are kept."):
        start_new_client()
        st.rerun()
with top_load, st.expander("📂 Returning client? Load their saved file"):
    st.caption("Loads their details and plan history. Then update their current weight "
               "to see what has changed since last time.")
    uploaded = st.file_uploader(
        "Client file (.json)", type=["json"], label_visibility="collapsed",
        key=f"client_file_{st.session_state['_uploader_nonce']}",
    )
    if uploaded is not None:
        token = getattr(uploaded, "file_id", None) or f"{uploaded.name}:{uploaded.size}"
        if st.session_state.get("_loaded_token") != token:
            try:
                loaded_profile, loaded_history = parse_client_file(json.load(uploaded))
            except (json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError):
                st.error("That file could not be read. Choose a client file saved from "
                         "this app (a .json file).")
            else:
                apply_profile_to_widgets(loaded_profile)
                st.session_state["client_history"] = loaded_history
                st.session_state["_loaded_token"] = token
                summary = f"Loaded **{loaded_profile.client_name or 'client'}**"
                if loaded_history:
                    last = datetime.date.fromisoformat(loaded_history[-1]["date"])
                    count = len(loaded_history)
                    summary += (f" — {count} saved plan{'s' if count != 1 else ''}, "
                                f"most recent {last.strftime('%b %d, %Y')}")
                st.session_state["_loaded_summary"] = summary + "."
                st.rerun()

if st.session_state.get("_loaded_summary"):
    st.caption(f"✓ {st.session_state['_loaded_summary']}")


# ============================================================
#  INPUTS  (live — the page updates as values change)
# ============================================================

ss = st.session_state

# ---------- 1. Client ----------
section("Client")
c_name, c_age, c_gender = st.columns([3, 1, 1.3])
c_name.text_input("Client name", key="in_client_name", placeholder="First and last name")
c_age.number_input("Age", 16, 90, key="in_age", step=1)
c_gender.selectbox("Gender", GENDERS, key="in_gender")

c_ft, c_in, c_wt = st.columns(3)
c_ft.number_input("Height (ft)", 4, 7, key="in_feet", step=1)
c_in.number_input("Height (in)", 0, 11, key="in_inches", step=1)
c_wt.number_input("Current weight (lbs)", 80.0, 500.0, key="in_weight_lbs",
                  step=0.1, format="%.1f")

is_female = ss["in_gender"] == "Female"

# ---------- 2. Life stage (female clients only) ----------
life_stage = LIFE_STAGE_NONE
trimester = None
pre_pregnancy_weight = None
provider_cleared = False

if is_female:
    section("Life Stage")
    choice = st.radio("Is she pregnant or nursing?", LIFE_OPTIONS,
                      key="in_life_stage", horizontal=True)

    if choice == LIFE_STAGE_PREGNANT:
        life_stage = LIFE_STAGE_PREGNANT
        p_tri, p_pre = st.columns(2)
        with p_tri:
            trimester = st.radio(
                "Current trimester", [1, 2, 3], index=None, horizontal=True,
                format_func=lambda t: f"{TRIMESTER_LABELS[t]}", key="in_trimester",
                help="Weeks 1–13 are the 1st trimester, 14–27 the 2nd, 28 onward the 3rd.",
            )
        with p_pre:
            pre_pregnancy_weight = st.number_input(
                "Pre-pregnancy weight (lbs)", 80.0, 500.0, value=None, step=0.1,
                format="%.1f", key="in_pre_pregnancy_weight", placeholder="Optional",
                help="Her weight before this pregnancy. It gives a more accurate target "
                     "and her recommended weight-gain range. Leave blank if unknown — "
                     "current weight is used instead.",
            )
        provider_cleared = st.checkbox(CLEARANCE_LABEL, key="in_cleared_pregnant")

    elif choice == LIFE_STAGE_NURSING:
        life_stage = LIFE_STAGE_NURSING
        st.caption("The nursing adjustment assumes her baby is fed mostly breast milk.")
        provider_cleared = st.checkbox(CLEARANCE_LABEL, key="in_cleared_nursing")

is_pregnant = life_stage == LIFE_STAGE_PREGNANT

# ---------- 3. Goal & activity ----------
section("Goal & Activity")
g_goal, g_activity = st.columns(2)
with g_goal:
    if is_pregnant:
        st.selectbox("Primary goal", ["Maintenance — set for pregnancy"],
                     disabled=True, key="in_goal_locked")
        selected_goal = PREGNANCY_GOAL
    else:
        selected_goal = st.selectbox("Primary goal", GOALS, key="in_primary_goal")
with g_activity:
    st.selectbox("Activity level", ACTIVITY_OPTIONS, key="in_activity_level")

if is_pregnant:
    st.caption("Weight-change goals are switched off during pregnancy. Her plan is "
               "maintenance calories plus the increase for her trimester.")

uses_goal_weight = selected_goal in GOAL_WEIGHT_GOALS
if selected_goal == "Fat Loss":
    g_int, g_gw = st.columns(2)
    g_int.selectbox(
        "Fat loss intensity", FAT_LOSS_INTENSITIES, key="in_fat_loss_type",
        help="Low = 90% of TDEE  •  Moderate = 85%  •  Aggressive = 80%",
    )
    g_gw.number_input("Goal weight (lbs)", 80.0, 500.0, key="in_goal_weight_lbs",
                      step=0.1, format="%.1f")
elif uses_goal_weight:
    g_gw, _spacer = st.columns(2)
    g_gw.number_input("Goal weight (lbs)", 80.0, 500.0, key="in_goal_weight_lbs",
                      step=0.1, format="%.1f")

st.text_area(
    "Trainer notes (optional)", key="in_client_notes", height=80,
    placeholder="Dietary needs, medical considerations, training schedule, "
                "food preferences, travel weeks…",
    help="Printed on the report as coach notes.",
)

# ---------- Build the profile ----------
weight_lbs = float(ss["in_weight_lbs"])
override_g = None
if ss.get("in_protein_override_on") and ss.get("in_protein_override_g"):
    override_g = int(ss["in_protein_override_g"])

profile = ClientProfile(
    client_name=ss["in_client_name"].strip(),
    age=ss["in_age"],
    gender=ss["in_gender"],
    feet=ss["in_feet"],
    inches=ss["in_inches"],
    weight_lbs=weight_lbs,
    # Goals without a weight target keep goal weight equal to current weight.
    goal_weight_lbs=float(ss["in_goal_weight_lbs"]) if uses_goal_weight else weight_lbs,
    activity_level=ss["in_activity_level"],
    primary_goal=selected_goal,
    fat_loss_type=ss["in_fat_loss_type"] if selected_goal == "Fat Loss" else None,
    client_notes=ss["in_client_notes"].strip(),
    meals_per_day=int(ss.get("meals_per_day", 3)),
    review_weeks=int(ss.get("review_weeks", 3)),
    plan_date=datetime.date.today().isoformat(),
    life_stage=life_stage,
    trimester=trimester,
    pre_pregnancy_weight_lbs=pre_pregnancy_weight,
    provider_cleared=bool(provider_cleared),
    protein_override_g=override_g,
    fat_carb_balance=int(ss.get("fat_carb_slider", 50)),
)

# A manual protein number below the pregnancy / nursing minimum is not applied.
# It is reported next to the control instead of stopping the page, because the
# control that fixes it lives further down — stopping here would hide it.
override_problem = None
if profile.protein_override_g is not None:
    _minimum = minimum_protein_g(profile)
    if _minimum is not None and profile.protein_override_g < _minimum:
        _stage_word = "pregnancy" if profile.is_pregnant else "nursing"
        override_problem = (
            f"**Manual protein not applied.** {profile.protein_override_g}g is below the "
            f"recommended minimum for {_stage_word} (**{_minimum}g**). The standard amount "
            f"is being used — raise the manual number to at least {_minimum}g."
        )
        profile.protein_override_g = None

# ---------- Not ready yet? Say what is missing, calmly ----------
gate = life_stage_gate(profile)
if gate:
    st.markdown(
        f'<div class="bbc-gate"><div class="t">One more step</div>'
        f'<div class="d">{html.escape(gate)}</div></div>',
        unsafe_allow_html=True,
    )
    st.stop()

errors = validate_profile(profile)
if errors:
    for err in errors:
        st.error(err)
    st.stop()


# ============================================================
#  RESULTS
# ============================================================

plan = build_plan(profile, profile.fat_carb_balance)
snapshot = plan_snapshot(profile, plan)
history = ss.get("client_history") or []
previous = previous_snapshot(history, profile.plan_date)
progress = progress_summary(history, snapshot)

is_nursing = plan.life_stage == LIFE_STAGE_NURSING
tri_label = TRIMESTER_LABELS.get(plan.trimester, "")
delta = plan.daily_calorie_delta
pcts = plan.macro_percentages()

first_name = profile.client_name.split()[0] if profile.client_name else ""
section(f"{first_name}'s Daily Targets" if first_name else "Daily Targets", major=True)

# ---------- The four numbers that matter ----------
if is_pregnant:
    cal_sub = (f"includes +{plan.life_stage_add} · {tri_label} trimester"
               if plan.life_stage_add else "maintenance · 1st trimester")
elif is_nursing:
    cal_sub = f"includes +{plan.life_stage_add} for nursing"
elif delta < 0:
    cal_sub = f"{abs(delta):,} below maintenance"
elif delta > 0:
    cal_sub = f"{delta:,} above maintenance"
else:
    cal_sub = "at maintenance"

protein_sub = f"{plan.protein_per_lb(profile.weight_lbs):g} g per lb"
if plan.protein_overridden:
    protein_sub += " · set manually"
fat_sub = f"{pcts['Fat']:.0f}% of calories" if plan.has_valid_macros else "—"
carb_sub = f"{pcts['Carbs']:.0f}% of calories" if plan.has_valid_macros else "over-allocated"
carb_cls = "bbc-stat carb" + ("" if plan.has_valid_macros else " bad")

st.markdown(
    f"""<div class="bbc-hero">
      <div class="bbc-stat accent"><div class="lbl">Daily calories</div>
        <div class="val">{plan.target_calories:,}</div><div class="sub">{cal_sub}</div></div>
      <div class="bbc-stat protein"><div class="lbl">Protein</div>
        <div class="val">{plan.protein_g}<span class="unit">g</span></div>
        <div class="sub">{protein_sub}</div></div>
      <div class="bbc-stat fat"><div class="lbl">Fat</div>
        <div class="val">{plan.fat_g:g}<span class="unit">g</span></div>
        <div class="sub">{fat_sub}</div></div>
      <div class="{carb_cls}"><div class="lbl">Carbs</div>
        <div class="val">{plan.carb_g:g}<span class="unit">g</span></div>
        <div class="sub">{carb_sub}</div></div>
    </div>""",
    unsafe_allow_html=True,
)

if plan.has_valid_macros and sum(pcts.values()) > 0:
    st.markdown(
        f"""<div class="macro-bar">
        <div class="macro-seg" style="width:{pcts['Protein']}%;background:{INK};color:#fff;">
            Protein {pcts['Protein']:.0f}%</div>
        <div class="macro-seg" style="width:{pcts['Fat']}%;background:{BRAND_BLUE};color:{INK};">
            Fat {pcts['Fat']:.0f}%</div>
        <div class="macro-seg" style="width:{pcts['Carbs']}%;background:{BLUE_TINT};color:{INK};">
            Carbs {pcts['Carbs']:.0f}%</div>
        </div>""",
        unsafe_allow_html=True,
    )

# ---------- Supporting facts ----------
chips: list[tuple[str, str]] = [("BMR", f"{plan.bmr:,.0f}"), ("TDEE", f"{plan.tdee:,}")]
if is_pregnant:
    chips.append((f"{tri_label} trimester", f"+{plan.life_stage_add}"))
elif is_nursing:
    chips.append(("Nursing", f"+{plan.life_stage_add}"))
if delta:
    chips.append(("Deficit" if delta < 0 else "Surplus",
                  f"{abs(delta):,}/day · ~{abs(delta) * 7 / 3500:.2f} lb/wk"))
if plan.timeframe and not plan.floor_applied:
    chips.append(("To goal", f"~{plan.timeframe[0]} mo {plan.timeframe[1]} d"))
if plan.gain_range:
    chips.append(("Recommended gain", f"{plan.gain_range[0]}–{plan.gain_range[1]} lbs"))
chips.append(("Water", f"{plan.water_oz} oz"))
chips.append(("Fiber", f"{plan.fiber_g} g"))
st.markdown(
    '<div class="bbc-chips">' + "".join(
        f'<span class="bbc-chip"><span class="k">{html.escape(k)}</span>'
        f'<span class="v">{html.escape(v)}</span></span>' for k, v in chips
    ) + "</div>",
    unsafe_allow_html=True,
)

# These two blocks are always-present containers so that a note appearing or
# disappearing never shifts the tabs below and resets which tab is open.
stage_box = st.container()
flags_box = st.container()

# ---------- Pregnancy / nursing explanation ----------
stage_text = build_life_stage_text(profile, plan)
if stage_text:
    with stage_box:
        if is_pregnant:
            label = (f"Pregnancy adjustment — {tri_label} trimester, "
                     f"+{plan.life_stage_add} calories a day")
        else:
            label = f"Nursing adjustment — +{plan.life_stage_add} calories a day"
        with st.expander(label, expanded=True):
            st.markdown(
                '<div class="bbc-prose">'
                + "".join(f"<p>{paragraph}</p>" for paragraph in stage_text["paragraphs"])
                + f'<p class="note">{html.escape(stage_text["provider_note"])}</p></div>',
                unsafe_allow_html=True,
            )

# ---------- Coach flags ----------
if override_problem:
    with flags_box:
        st.error(override_problem, icon="🚫")
if plan.warnings:
    with flags_box:
        count = len(plan.warnings)
        st.warning(
            f"**{count} thing{'s' if count != 1 else ''} to check** — for your judgment, "
            f"not printed on the report.\n\n" + "\n".join(f"- {w}" for w in plan.warnings),
            icon="⚠️",
        )

# ---------- Detail, one topic at a time ----------
# The key keeps the open tab open when the inputs above change shape
# (for example, switching goal adds or removes the goal-weight field).
tab_tune, tab_food, tab_why, tab_progress = st.tabs(
    ["Fine-tune", "Food guide", "Why these numbers", "Progress"], key="results_tabs",
)

with tab_tune:
    st.markdown("**Fat / carb balance**")
    st.markdown('<div class="bbc-ends"><span>← More fat</span><span>More carbs →</span></div>',
                unsafe_allow_html=True)
    with st.container(key="balance_slider"):
        st.slider("Fat / carb balance", 0, 100, step=5, key="fat_carb_slider",
                  label_visibility="collapsed", format="%d")
    if plan.protein_overridden:
        st.caption(
            f"Fat is **{plan.actual_fat_pct * 100:.0f}% of total calories** after the "
            f"protein adjustment. Carbohydrates take the remainder."
        )
    else:
        st.caption(
            f"Fat is set at **{plan.fat_pct * 100:.0f}% of total calories** (centered = "
            f"30%, range 20–40%). Carbohydrates take the remainder."
        )

    st.markdown("**Protein**")
    _rule_anchor, rule_mult = PROTEIN_RULES.get(
        PREGNANCY_GOAL if is_pregnant else profile.primary_goal, ("current", 1.0))
    st.caption(
        f"Standard rule for this goal: {plan.protein_anchor_label} × {rule_mult:.1f} = "
        f"**{plan.formula_protein_g}g**."
    )
    override_on = st.toggle(
        "Set protein manually", key="in_protein_override_on",
        help="For clients who cannot realistically eat the standard amount. Total "
             "calories stay the same; the difference is split evenly between fat "
             "and carbs.",
    )
    if override_on:
        if "in_protein_override_g" not in ss:
            ss["in_protein_override_g"] = int(_clamp(
                plan.formula_protein_g, PROTEIN_OVERRIDE_MIN_G, PROTEIN_OVERRIDE_MAX_G, 150))
        o_input, o_note = st.columns([1, 2], vertical_alignment="bottom")
        o_input.number_input("Protein target (g)", PROTEIN_OVERRIDE_MIN_G,
                             PROTEIN_OVERRIDE_MAX_G, step=5, key="in_protein_override_g")
        if override_problem:
            o_note.caption("Not applied — below the minimum for this client. "
                           "See the note above.")
        elif plan.protein_overridden:
            moved = abs(plan.formula_protein_g - plan.protein_g) * 4
            direction = "into" if plan.protein_g < plan.formula_protein_g else "out of"
            o_note.caption(
                f"{plan.formula_protein_g}g → **{plan.protein_g}g**. {moved:,} calories "
                f"moved evenly {direction} fat and carbs. Total calories unchanged."
            )
        else:
            o_note.caption("Matches the standard rule — change the number to adjust.")

with tab_food:
    meals = st.radio("Meals per day", MEAL_OPTIONS, horizontal=True, key="meals_per_day")
    if plan.has_valid_macros:
        pm = plan.per_meal(meals)
        st.markdown(
            f"Split evenly, each meal lands near **{pm['calories']:,} cal** — "
            f"{pm['protein_g']}g protein · {pm['fat_g']}g fat · {pm['carb_g']}g carbs."
        )

        st.markdown("**A sample day**")
        rows = "".join(
            f"<tr><td><b>{html.escape(m['name'])}</b></td>"
            f"<td><span class='idea'>{html.escape(m['idea'])}</span></td>"
            f"<td class='num'>{m['calories']:,}</td><td class='num'>{m['protein_g']}</td>"
            f"<td class='num'>{m['fat_g']}</td><td class='num'>{m['carb_g']}</td></tr>"
            for m in plan.sample_day(meals)
        )
        st.markdown(
            "<table class='bbc-table'><thead><tr><th>Meal</th><th>Idea</th>"
            "<th class='num'>Cal</th><th class='num'>P</th><th class='num'>F</th>"
            f"<th class='num'>C</th></tr></thead><tbody>{rows}</tbody></table>",
            unsafe_allow_html=True,
        )
        st.caption("One way the day could come together. Swap foods freely — aim for the "
                   "daily totals, not a copy of this.")

        st.markdown("**What each macro looks like in real food**")
        anchors = plan.food_anchors()
        body = "".join(
            f"<tr><td>{html.escape(p)}</td><td>{html.escape(f)}</td>"
            f"<td>{html.escape(c)}</td></tr>"
            for p, f, c in zip(anchors["protein"], anchors["fat"], anchors["carb"])
        )
        st.markdown(
            f"<table class='bbc-table'><thead><tr><th>Protein · {plan.protein_g}g</th>"
            f"<th>Fat · {plan.fat_g:g}g</th><th>Carbs · {plan.carb_g:g}g</th></tr></thead>"
            f"<tbody>{body}</tbody></table>",
            unsafe_allow_html=True,
        )
        st.caption("Each line is one way to hit that macro for the whole day with a "
                   "single food — yardsticks, not meal plans.")
    else:
        st.caption("Meal and food breakdowns appear once the macro split is valid — "
                   "adjust the balance or protein under Fine-tune.")

with tab_why:
    st.markdown("**Why these calories**")
    st.markdown(md(build_why_text(profile, plan)))

    st.markdown("**How the macros are set**")
    if plan.protein_overridden:
        protein_line = (f"Protein was set manually at **{plan.protein_g}g** (the standard "
                        f"rule gives {plan.formula_protein_g}g).")
    else:
        protein_line = (f"Protein is set first, from **{plan.protein_anchor_label}**, "
                        f"because it is the target with the least room to compromise — "
                        f"it protects lean mass and drives satiety.")
    st.markdown(
        f"{protein_line} Fat is then set as a share of total calories to support "
        f"hormone function, and carbohydrates take what remains as training fuel. Use "
        f"**Fine-tune** to shift the fat/carb split toward what the client actually "
        f"eats and performs on."
    )

    GOAL_NOTES = {
        "Low": "A conservative deficit. Slower on paper, but far easier to sustain — "
               "which is usually what determines the outcome.",
        "Moderate": "A balanced deficit. Meaningful weekly progress that most clients can "
                    "hold for a full phase.",
        "Aggressive": "A larger deficit. Best for clients with more to lose, good adherence "
                      "history, and a defined end date. Watch recovery and training quality.",
        "Muscle Gain": "A controlled surplus supports growth while limiting fat gain. Pair "
                       "with progressive overload — a surplus without a training stimulus "
                       "is just a surplus.",
        "Reverse Diet": "Calories increase gradually to restore energy, hormone function, "
                        "and metabolic rate after dieting. Expect some weight change; that "
                        "is the point.",
        "Body Recomposition": "A small deficit with high protein and consistent resistance "
                              "training. Scale weight may barely move while body composition "
                              "shifts — track photos and measurements too.",
        "Maintenance": "Calories support performance, recovery, and consistency without "
                       "pushing weight in either direction.",
        "Pregnancy": "The aim is steady, well-fueled training and healthy weight gain — "
                     "not weight change. Recheck her targets at each new trimester.",
    }
    if is_pregnant:
        note_key = "Pregnancy"
    elif profile.primary_goal == "Fat Loss":
        note_key = profile.fat_loss_type
    else:
        note_key = profile.primary_goal
    if note_key in GOAL_NOTES:
        card(GOAL_NOTES[note_key])

with tab_progress:
    shown_any = False

    # ---------- Progress so far (returning clients) ----------
    if progress:
        shown_any = True
        first, last = progress["first"], progress["previous"]
        earlier_plans = len(progress["series"]) - 1
        st.markdown(
            f"<b>Progress so far</b><span class='bbc-aside'>"
            f"{earlier_plans} earlier plan{'s' if earlier_plans != 1 else ''} on file"
            f" · first on {short_date(first['date'], with_year=True)}</span>",
            unsafe_allow_html=True,
        )

        tiles: list[tuple[str, str, str]] = []
        if progress["has_distinct_first"]:
            tiles.append(("Since first plan", signed(progress["total_change"], "lbs"),
                          f"from {first['weight_lbs']:g} lbs · {short_date(first['date'])}"))
        gap = progress["last_days"]
        tiles.append(("Since last plan", signed(progress["last_change"], "lbs"),
                      f"{gap} day{'s' if gap != 1 else ''} ago · {short_date(last['date'])}"))
        if progress["pct_to_goal"] is not None:
            tiles.append(("Goal progress", f"{progress['pct_to_goal']}%",
                          f"{progress['done_lbs']:g} of {progress['span_lbs']:g} lbs"))
        if not is_pregnant and last.get("life_stage") != LIFE_STAGE_PREGNANT:
            expected = progress["expected_pace"]
            if expected is None:
                plan_note = "since the last plan"
            elif expected == 0:
                plan_note = "plan: hold steady"
            else:
                plan_note = f"plan: about {signed(expected, decimals=2)}"
            if progress["pace"] is None:
                tiles.append(("Weekly pace", "—", "under a week — too soon to tell"))
            else:
                pace_text = signed(progress["pace"], "lb/wk", decimals=2)
                tiles.append(("Weekly pace",
                              "Steady" if pace_text == "No change" else pace_text, plan_note))

        with st.container(key="progress_tiles"):
            for col, (label, value, note) in zip(st.columns(len(tiles)), tiles):
                col.metric(label, value, delta=note, delta_color="off")

        if progress["show_chart"]:
            series = progress["series"]
            alt_text = (f"Weight chart: {series[0]['weight_lbs']:g} lbs on "
                        f"{short_date(series[0]['date'], True)} to "
                        f"{series[-1]['weight_lbs']:g} lbs on "
                        f"{short_date(series[-1]['date'], True)}.")
            if progress["goal_weight"] is not None:
                alt_text += f" Goal weight {progress['goal_weight']:g} lbs."
            st.vega_lite_chart(weight_chart_spec(series, progress["goal_weight"]),
                               width="stretch", theme=None, alt=alt_text,
                               key="weight_chart")
        else:
            st.caption("A weight chart appears here once three plans are saved.")

    if plan.timeframe and not plan.floor_applied:
        shown_any = True
        months, days, weeks = plan.timeframe
        st.markdown("**Goal estimate**")
        with st.container(key="goal_tiles"):
            t1, t2, t3 = st.columns(3)
            t1.metric("Goal weight", f"{profile.goal_weight_lbs:g} lbs")
            t2.metric("Still to go" if progress else "Change needed",
                      f"{abs(profile.goal_weight_lbs - profile.weight_lbs):g} lbs")
            t3.metric("Estimated time", f"{months} mo, {days} d")
        target_date = datetime.date.today() + datetime.timedelta(weeks=weeks)
        st.caption(
            f"At the planned rate, that lands around **{target_date.strftime('%B %Y')}**. "
            f"Estimates assume steady adherence; real progress is rarely linear."
        )

    if is_pregnant and plan.gain_range:
        shown_any = True
        st.markdown("**Pregnancy weight gain**")
        with st.container(key="preg_tiles"):
            w1, w2, w3 = st.columns(3)
            w1.metric("Pre-pregnancy BMI", f"{plan.pre_pregnancy_bmi:g}",
                      help=plan.pre_pregnancy_bmi_category)
            w2.metric("Recommended total", f"{plan.gain_range[0]}–{plan.gain_range[1]} lbs")
            w3.metric("So far", f"{plan.gain_so_far:+g} lbs")
        st.caption("Recommended total gain across the whole pregnancy for a single baby, "
                   "based on her pre-pregnancy BMI.")

    # ---------- What changed in the plan itself ----------
    if previous:
        plan_rows = [r for r in compare_snapshots(previous, snapshot)
                     if r["key"] != "weight_lbs"]
        if plan_rows:
            st.markdown(f"**Plan changes since {short_date(previous['date'], True)}**")
            body = ""
            for row in plan_rows:
                fmt = f"{{:,.{row['decimals']}f}}"
                unit = "" if row["unit"] == "cal" else " g"
                body += (
                    f"<tr><td>{row['label']}</td>"
                    f"<td class='num'>{fmt.format(row['before'])}{unit}</td>"
                    f"<td class='num'>{fmt.format(row['after'])}{unit}</td>"
                    f"<td class='num'>{signed(row['change'], decimals=row['decimals'])}</td></tr>"
                )
            st.markdown(
                "<table class='bbc-table'><thead><tr><th>Daily target</th>"
                "<th class='num'>Last plan</th><th class='num'>This plan</th>"
                f"<th class='num'>Change</th></tr></thead><tbody>{body}</tbody></table>",
                unsafe_allow_html=True,
            )

    if history:
        shown_any = True
        with st.expander(f"All saved plans ({len(history)})"):
            table_rows = "".join(
                f"<tr><td>{datetime.date.fromisoformat(e['date']).strftime('%b %d, %Y')}</td>"
                f"<td class='num'>{float(e['weight_lbs']):g}</td>"
                f"<td class='num'>{int(e['target_calories']):,}</td>"
                f"<td class='num'>{e.get('protein_g', '—')}</td>"
                f"<td class='num'>{e.get('fat_g', '—')}</td>"
                f"<td class='num'>{e.get('carb_g', '—')}</td>"
                f"<td>{html.escape(str(e.get('primary_goal') or '—'))}</td></tr>"
                for e in reversed(history)
            )
            st.markdown(
                "<div class='bbc-scroll'><table class='bbc-table'><thead><tr><th>Date</th>"
                "<th class='num'>Weight</th>"
                "<th class='num'>Calories</th><th class='num'>P</th><th class='num'>F</th>"
                f"<th class='num'>C</th><th>Goal</th></tr></thead><tbody>{table_rows}"
                "</tbody></table></div>",
                unsafe_allow_html=True,
            )

    if not previous:
        if shown_any:
            st.caption("To track change over time, save the client file below and load it "
                       "at the next session.")
        else:
            st.markdown("**No history yet**")
            st.caption("Save the client file below after this session. Load it next time "
                       "and this tab will show what has changed — weight, pace, and the "
                       "plan itself — with a weight chart once three plans are saved.")


# ============================================================
#  EXPORT & SHARE
# ============================================================

section("Export & Share", major=True)

safe_name = ("".join(c for c in profile.client_name if c.isalnum() or c in " -_")
             .strip().replace(" ", "_") or "Client")
today = datetime.date.today()

x_review, x_note = st.columns([1.3, 1], vertical_alignment="bottom")
with x_review:
    review_weeks = st.select_slider(
        "Check in again after", options=REVIEW_OPTIONS, key="review_weeks",
        format_func=lambda w: "No date" if w == 0 else ("1 week" if w == 1 else f"{w} weeks"),
        help="Sets the review date printed on the report.",
    )
with x_note:
    if review_weeks:
        review_date = today + datetime.timedelta(weeks=review_weeks)
        st.caption(f"Review date on the report: **{review_date.strftime('%B %d, %Y')}**")
    else:
        st.caption("No review date will be printed.")

# The PDF is rebuilt whenever anything that feeds it changes, so the download
# can never be out of step with what is on screen.
pdf_options = dict(
    trainer_name=ss.get("trainer_name", ""),
    trainer_email=ss.get("trainer_email", ""),
    gym_location=ss.get("gym_location", ""),
    include_member_guide=include_guide,
    show_food_anchors=show_anchors,
    show_sample_day=show_sample_day,
    show_tracker=show_tracker,
)
fingerprint = json.dumps(
    {"profile": profile.to_dict(), "options": pdf_options, "history": history},
    sort_keys=True, default=str,
)
if ss.get("_pdf_fingerprint") != fingerprint:
    try:
        ss["_pdf_bytes"] = generate_pdf(profile, plan, previous=previous,
                                        history=history, **pdf_options).getvalue()
        ss["_pdf_fingerprint"] = fingerprint
    except Exception:  # noqa: BLE001 — show a message rather than a broken page
        ss["_pdf_bytes"] = None
        ss["_pdf_fingerprint"] = None

x_pdf, x_save = st.columns(2)
with x_pdf:
    if ss.get("_pdf_bytes"):
        st.download_button(
            "⬇️ Download PDF report", data=ss["_pdf_bytes"],
            file_name=f"Nutrition_Report_{safe_name}_{today.isoformat()}.pdf",
            mime="application/pdf", width="stretch", type="primary",
            on_click="ignore",
        )
    else:
        st.error("The PDF could not be built. Check the inputs above and try again.")
with x_save:
    st.download_button(
        "💾 Save client file",
        data=json.dumps(build_client_file(profile, plan, history), indent=2),
        file_name=f"Client_{safe_name}.json",
        mime="application/json", width="stretch", type="secondary",
        on_click="ignore",
        help="Saves their details and this plan to your computer. Load it next "
             "session to pick up where you left off and track progress.",
    )

if not profile.client_name:
    st.caption("Add a client name at the top to personalize the report and file names.")

# ---------- Email draft ----------
macro_line = f"Protein {plan.protein_g}g | Fat {plan.fat_g:g}g | Carbs {plan.carb_g:g}g"
signature = ss.get("trainer_name", "").strip() or "[Your Name]"
stage_email = ""
if stage_text:
    stage_email = (
        f"\n{stage_text['title']}:\n"
        + "\n".join(plain(p) for p in stage_text["paragraphs"])
        + f"\n\n{stage_text['provider_note']}\n"
    )

email_body = f"""Subject: Your Personalized Nutrition Plan

Hi {profile.first_name},

Here are your nutrition targets:

Daily Calories: {plan.target_calories:,}
Macros: {macro_line}

Why these numbers:
{plain(build_why_text(profile, plan))}
{stage_email}
Remember, these are a starting point. We'll track how you feel and perform
over the next two to three weeks and adjust from there.

Questions? Bring them to your next session.

{signature}
Burn Boot Camp"""

with st.expander("📋 Email draft"):
    st.caption("Use the copy icon at the top-right of the box.")
    st.code(email_body, language=None, wrap_lines=True)

# ---------- Secondary actions ----------
a_base, a_print, a_new = st.columns(3)
with a_base:
    st.link_button("📝 Client notes (Basecamp)", BASECAMP_URL, width="stretch")
with a_print:
    # A plain button in the page itself (no iframe), so it matches its
    # neighbours exactly. The markup is static — no user input reaches it.
    st.html(
        """
        <button id="bbc-print" class="bbc-print-btn" type="button">🖨️ Print this page</button>
        <script>
          (function () {
            var btn = document.getElementById("bbc-print");
            // Assigning (not adding) the handler keeps it to exactly one,
            // however many times this block is re-run.
            if (btn) { btn.onclick = function () { window.print(); }; }
          })();
        </script>
        """,
        unsafe_allow_javascript=True,
    )
with a_new:
    if st.button("🧹 Start a new client", type="secondary", width="stretch",
                 help="Clears this client. Your trainer details and report options "
                      "are kept."):
        start_new_client()
        st.rerun()

st.markdown(
    f'<div class="disclaimer"><strong>Disclaimer:</strong> {disclaimer_text(plan)}</div>',
    unsafe_allow_html=True,
)
