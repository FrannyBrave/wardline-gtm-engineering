"""Streamlit demo over the Wardline DuckDB warehouse. Synthetic data only."""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import AS_OF_DATE, DUCKDB_PATH
from wardline.demo import (
    account_names,
    approval_log,
    customer_health,
    daily_run_history,
    followup_tasks,
    funnel_stages,
    outbound_funnel,
    patch_plan,
    paying_customers_sent_to_bdrs,
    prepare_demo_warehouse,
    record_approval,
    routed_signals,
    stale_patches,
    system_health_report,
    trustworthy_arr,
)
from wardline.followup import attach_followup_status
from wardline.quality import run_quality_gates

NAVY = "#0F4C5C"
TEAL = "#1F7A8C"
SAND = "#C4A574"
INK = "#1B2838"
SLATE = "#5C6B73"
RED = "#B23A48"
GOLD = "#C48A2A"
GREEN = "#2F7D4A"
CHART_COLORS = [NAVY, TEAL, SAND, RED, GOLD, GREEN]
PRIORITY_COLORS = {"P1": RED, "P2": GOLD, "P3": TEAL}
HEALTH_COLORS = {"Red": RED, "Yellow": GOLD, "Green": GREEN}

REASON_LABELS = {
    "ICP_TITLE": "Title is not a buyer",
    "PERSONAL_EMAIL": "Personal email",
    "NON_BUYER_PERSONA": "Not a buyer",
    "EXISTING_CUSTOMER": "Already a customer",
    "LIKELY_BOUNCE": "Email likely to bounce",
    "DUPLICATE_CONTACT": "Duplicate contact",
    "OUTBOUND_READY": "Ready for outbound",
}
PRIORITY_LABELS = {
    "P1": "Urgent",
    "P2": "Soon",
    "P3": "Watch",
}
FOLLOWUP_LABELS = {
    "task created": "Task created",
    "open": "Open",
    "completed": "Completed",
    "overdue": "Overdue",
    "n/a": "Not urgent",
}
DESTINATION_LABELS = {
    "expansion_alert": "Expansion alert",
    "account_save_alert": "Account save alert",
    "net_new_routing": "Net new routing",
    "open_opportunity_routing": "Open opportunity routing",
    "nurture_log": "Nurture log",
}
ROLE_LABELS = {
    "bdr": "Outbound rep",
    "ae": "Account executive",
    "csm_ae": "Customer success and account executive",
    "nurture_log": "Nurture log",
}
SIGNAL_LABELS = {
    "partner_risk_finding": "Partner risk finding",
    "high_usage_spike": "High usage spike",
    "pricing_page": "Pricing page",
    "free_trial": "Free trial",
    "free_cloud_security_check": "Free cloud security check",
    "expansion_sixth_server": "Sixth server expansion",
    "webinar": "Webinar",
}
SYSTEM_LABELS = {"hubspot": "HubSpot", "salesforce": "Salesforce"}
FIELD_LABELS = {
    "lifecycle_stage": "Lifecycle stage",
    "contract_value": "Contract value",
    "plan_tier": "Plan tier",
    "domain": "Domain",
}
PATCH_REASON_LABELS = {
    "STAGE_LIFECYCLE_DRIFT": "Sales stage does not match",
    "ACV_DRIFT": "Contract value does not match",
    "TIER_MISMATCH": "Plan does not match",
    "DUPLICATE_ALIAS_ACCOUNT": "Same company under two names",
}
GATE_LABELS = {
    "build1_raw_rows": "Outbound rows in",
    "build1_outbound_ready_buyers": "Verified buyers",
    "build1_canonical_accounts": "Companies on the buyer list",
    "build1_bdr_collisions": "Companies with two outbound owners",
    "build1_buyer_file_count": "Buyer file count",
    "build1_decision_rows": "Outbound decision rows",
    "build1_reason_codes": "Rows missing a drop reason",
    "build2_source_units": "Buying signals in",
    "build2_source_units_accounted": "Buying signals accounted for",
    "build2_customer_leaks": "Paying customers sent to outbound reps",
    "build3_patch_count": "Proposed CRM fixes",
    "build3_dry_run": "CRM fixes stay preview only",
    "build3_trustworthy_arr": "Yearly revenue both systems can defend",
    "build3_drifted_accounts": "Accounts whose billing does not match",
    "build4_customers_scored": "Customers scored",
    "build4_true_arr_at_risk": "Yearly revenue at risk",
    "build4_arr_mismatches": "Revenue mismatches with the CRM check",
}
VIEW_CAPTIONS = {
    "overview": (
        "Wardline helps sales, finance, and customer success trust the same customer numbers. "
        "This page shows the four checks on a synthetic company: clean outbound lists, route buying signals, fix CRM mismatches, and flag customers who may leave."
    ),
    "outbound": (
        "Sales reps waste time on bad emails and the same company pitched twice. "
        "This screen shows who was removed from the outbound list, why they were removed, and the verified buyers who remain."
    ),
    "signals": (
        "Trials, usage jumps, and partner risk notes used to sit with no owner. "
        "This screen shows each buying signal, who should follow up, and the date that follow-up is due."
    ),
    "patches": (
        "Salesforce and HubSpot disagree about some customers. "
        "This screen shows each fix Wardline proposes, and nothing changes in the CRM until a person approves it."
    ),
    "health": (
        "Customer success often hears about churn only after the renewal email. "
        "This screen shows which customers look at risk, why they look at risk, and how much yearly revenue is tied to them."
    ),
    "quality": (
        "A pipeline is only useful if the headline numbers stay honest. "
        "This screen shows the named day 0 checks on the latest outputs and whether each check passed. Those day 0 checks use the fixed synthetic totals."
    ),
    "daily": (
        "A GTM team needs the pipelines to run on fresh data without repeating yesterday's work. "
        "This screen shows each daily run and how many records were new versus skipped."
    ),
    "system": (
        "A silent pipeline failure is easy to miss. "
        "This screen shows the latest health checks, whether each one passed, and the runbook section to open if it did not."
    ),
}
MONEY_GATES = {"build3_trustworthy_arr", "build4_true_arr_at_risk"}

st.set_page_config(
    page_title="Wardline GTM Engine",
    page_icon="🛡️",
    layout="wide",
)
st.markdown(
    """
    <style>
    [data-testid="stCaptionContainer"],
    [data-testid="stCaptionContainer"] p,
    .stCaption {
        color: #3A4650 !important;
        opacity: 1 !important;
    }
    .view-caption {
        color: #1B2838 !important;
        font-size: 1.05rem;
        line-height: 1.45;
        font-weight: 500;
        margin: 0 0 0.75rem 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def money(value: object) -> str:
    number = float(value or 0)
    return f"${number:,.0f}"


def readable_date(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, datetime):
        return value.strftime("%b %-d, %Y")
    if isinstance(value, date):
        return value.strftime("%b %-d, %Y")
    text = str(value)
    if not text or text.lower() == "nat":
        return ""
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return text
    return parsed.strftime("%b %-d, %Y")


def label(mapping: dict[str, str], value: object) -> str:
    text = "" if value is None else str(value)
    return mapping.get(text, text.replace("_", " ").strip().capitalize())


def _followup_status_label(status: object, rep: object) -> str:
    text = "" if status is None else str(status).strip()
    label_text = FOLLOWUP_LABELS.get(text or "n/a", text or "Not urgent")
    rep_name = "" if rep is None else str(rep).strip()
    if text and rep_name:
        return f"{label_text} ({rep_name})"
    return label_text


def short_patch_id(patch_id: object) -> str:
    text = str(patch_id)
    return text[-8:] if len(text) > 8 else text


def chart_layout(fig: go.Figure, height: int = 320) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=12, r=36, t=28, b=48),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Source Sans 3, Segoe UI, sans-serif", color=INK, size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        colorway=CHART_COLORS,
    )
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#E4E0DA")
    return fig


@st.cache_resource
def load_warehouse() -> str:
    prepare_demo_warehouse(DUCKDB_PATH)
    return str(DUCKDB_PATH)


@st.cache_data
def cached_funnel(db_path: str) -> dict:
    return outbound_funnel(Path(db_path))


@st.cache_data
def cached_funnel_stages() -> list[dict]:
    return funnel_stages()


@st.cache_data
def cached_signals(db_path: str):
    return routed_signals(Path(db_path))


@st.cache_data
def cached_followup_tasks(db_path: str):
    return followup_tasks(Path(db_path))


@st.cache_data
def cached_health(db_path: str):
    return customer_health(Path(db_path))


@st.cache_data
def cached_patches(db_path: str, decision_count: int):
    del decision_count
    return patch_plan(Path(db_path))


@st.cache_data
def cached_stale_patches(db_path: str, decision_count: int):
    del decision_count
    return stale_patches(Path(db_path))


@st.cache_data
def cached_account_names(db_path: str) -> dict[str, str]:
    return account_names(Path(db_path))


@st.cache_data
def cached_arr(db_path: str) -> float:
    return trustworthy_arr(Path(db_path))


@st.cache_data
def cached_leaks(db_path: str) -> int:
    return paying_customers_sent_to_bdrs(Path(db_path))


@st.cache_data
def cached_quality() -> dict:
    return run_quality_gates()


@st.cache_data
def cached_approvals(db_path: str, decision_count: int):
    del decision_count
    return approval_log(Path(db_path))


def render_view_caption(view: str) -> None:
    st.markdown(f"<p class='view-caption'>{VIEW_CAPTIONS[view]}</p>", unsafe_allow_html=True)


def render_sidebar() -> None:
    st.sidebar.markdown("### Wardline")
    st.sidebar.write(
        "Wardline is a synthetic B2B cloud security SaaS company. "
        "Four pipelines clean outbound lists, route buying signals, "
        "reconcile CRM and yearly revenue, and flag churn risk. "
        "All data is synthetic and no keys are needed."
    )
    st.sidebar.markdown("[GitHub repository](https://github.com/FrannyBrave/wardline-gtm-engineering)")
    st.sidebar.markdown("[Live sandbox run (HubSpot, Salesforce, Slack)](https://github.com/FrannyBrave/wardline-gtm-engineering#live-sandbox-run)")
    st.sidebar.caption("Built by Francesca Djoufack")


def render_overview(db_path: str) -> None:
    st.subheader("Overview")
    render_view_caption("overview")
    st.write("Four checks that make sales, finance, and customer success trust the numbers again.")
    funnel = cached_funnel(db_path)
    signals = cached_signals(db_path)
    health = cached_health(db_path)
    quality = cached_quality()
    passed = quality["gate_count"] - quality["failed_count"]
    arr_at_risk = float(health["true_arr_at_risk"].sum())

    kpis = st.columns(3)
    kpis[0].metric(
        "Verified buyers",
        f"{funnel['verified_buyers']} from {funnel['rows_in']} rows",
        help="People who passed the outbound checks and can be contacted.",
    )
    kpis[1].metric(
        "Two owners on one company",
        funnel["bdr_collisions"],
        help="A collision means two outbound reps own the same company.",
    )
    kpis[2].metric(
        "Buying signals routed",
        len(signals),
        delta=f"{cached_leaks(db_path)} paying customers sent to outbound reps",
        delta_color="off",
        help="Each signal has one owner. Paying customers stay off cold outbound lists.",
    )
    kpis = st.columns(3)
    kpis[0].metric(
        "Yearly revenue both systems can defend",
        money(cached_arr(db_path)),
        help="Annual contract value after Stripe and Salesforce are reconciled.",
    )
    kpis[1].metric(
        "Yearly revenue at risk",
        money(arr_at_risk),
        help="Annual contract value on customers scored red.",
    )
    kpis[2].metric("Quality checks passed", f"{passed}/{quality['gate_count']}")

    builds = st.columns(2)
    with builds[0]:
        st.markdown("**Build 1. Outbound funnel**")
        st.caption("What this proves: only verified buyers make it onto the final list, and no company has two outbound owners.")
        stages = pd.DataFrame(cached_funnel_stages())
        fig = go.Figure(
            go.Funnel(
                y=stages["stage"],
                x=stages["rows"],
                marker=dict(color=[NAVY, TEAL, TEAL, SAND, GREEN]),
                textinfo="value",
                textposition="inside",
            )
        )
        st.plotly_chart(chart_layout(fig, 260), width="stretch")
        st.caption("Open the Outbound funnel tab for drop reasons and the buyer list.")
    with builds[1]:
        st.markdown("**Build 2. Routed signals**")
        st.caption("What this proves: each buying signal has an owner, and paying customers stay off outbound lists.")
        dest = (
            signals.assign(destination=signals["routing_destination"].map(lambda value: label(DESTINATION_LABELS, value)))
            .groupby("destination", as_index=False)
            .size()
            .rename(columns={"size": "signals"})
            .sort_values("signals", ascending=True)
        )
        fig = go.Figure(go.Bar(x=dest["signals"], y=dest["destination"], orientation="h", marker_color=NAVY))
        st.plotly_chart(chart_layout(fig, 260), width="stretch")
        st.caption("Open the Routed signals tab for urgency, owner, and the follow-up date.")

    builds = st.columns(2)
    with builds[0]:
        st.markdown("**Build 3. CRM patch plan**")
        st.caption("What this proves: HubSpot and Salesforce mismatches are listed as preview fixes, with yearly revenue both systems can defend.")
        patches = cached_patches(db_path, _approval_count(db_path))
        summary = (
            patches.groupby(["target_system", "field"], as_index=False)
            .size()
            .rename(columns={"size": "patches"})
        )
        summary["label"] = summary.apply(
            lambda row: f"{label(SYSTEM_LABELS, row['target_system'])} {label(FIELD_LABELS, row['field']).lower()}",
            axis=1,
        )
        summary = summary.sort_values("patches", ascending=True)
        fig = go.Figure(go.Bar(x=summary["patches"], y=summary["label"], orientation="h", marker_color=TEAL))
        st.plotly_chart(chart_layout(fig, 260), width="stretch")
        st.caption("Open the CRM patch plan tab to approve or reject a proposed fix locally.")
    with builds[1]:
        st.markdown("**Build 4. Churn health**")
        st.caption("What this proves: every customer has a health score, and yearly revenue at risk matches the reconciled revenue.")
        counts = health["health_score"].value_counts().reindex(["Red", "Yellow", "Green"]).fillna(0)
        fig = go.Figure(
            go.Pie(
                labels=counts.index.tolist(),
                values=counts.tolist(),
                hole=0.55,
                marker=dict(colors=[HEALTH_COLORS[name] for name in counts.index]),
            )
        )
        st.plotly_chart(chart_layout(fig, 260), width="stretch")
        st.caption("Open the Churn health tab for customer success risk and the customer list.")


def render_outbound(db_path: str) -> None:
    render_view_caption("outbound")
    st.caption(
        "How to read this: start with rows in, then the drop reasons. "
        "The verified buyers are the only names an outbound rep should email. "
        "Two owners means two reps own the same company."
    )
    funnel = cached_funnel(db_path)
    cols = st.columns(4)
    cols[0].metric("Rows in", funnel["rows_in"])
    cols[1].metric("Rows dropped", funnel["rows_dropped"])
    cols[2].metric("Verified buyers out", funnel["verified_buyers"])
    cols[3].metric("Two owners on one company", funnel["bdr_collisions"])

    left, right = st.columns(2)
    with left:
        st.subheader("Outbound funnel")
        stages = pd.DataFrame(cached_funnel_stages())
        fig = go.Figure(
            go.Funnel(
                y=stages["stage"],
                x=stages["rows"],
                marker=dict(color=[NAVY, TEAL, TEAL, SAND, GREEN]),
                textinfo="value",
                textposition="inside",
            )
        )
        st.plotly_chart(chart_layout(fig, 360), width="stretch")
    with right:
        st.subheader("Rows dropped by reason")
        drops = funnel["drop_counts"].copy()
        drops["reason"] = drops["reason_code"].map(lambda value: label(REASON_LABELS, value))
        drops = drops.sort_values("rows_dropped", ascending=True)
        fig = go.Figure(
            go.Bar(
                x=drops["rows_dropped"],
                y=drops["reason"],
                orientation="h",
                marker_color=NAVY,
                text=drops["rows_dropped"],
                textposition="outside",
                cliponaxis=False,
            )
        )
        drop_chart = chart_layout(fig, 360)
        drop_chart.update_layout(margin=dict(l=12, r=48, t=28, b=48))
        st.plotly_chart(drop_chart, width="stretch")

    st.subheader("Verified buyers")
    buyers = funnel["buyers"][
        ["canonical_account_name", "canonical_domain", "email", "title", "bdr_owner", "icp_score"]
    ].rename(
        columns={
            "canonical_account_name": "Account",
            "canonical_domain": "Domain",
            "email": "Email",
            "title": "Title",
            "bdr_owner": "Outbound owner",
            "icp_score": "Fit score",
        }
    )
    st.dataframe(buyers, width="stretch", hide_index=True)


def render_signals(db_path: str) -> None:
    render_view_caption("signals")
    st.caption(
        "How to read this: each row is one buying signal. "
        "Owner and follow-up date say who acts and by when. "
        "Follow-up status is the preview Salesforce task for each urgent signal, with the Wardline rep name. "
        "Why it routed there is the rule that kept a customer out of cold outbound."
    )
    signals = cached_signals(db_path).copy()
    signals = attach_followup_status(signals, cached_followup_tasks(db_path), as_of=AS_OF_DATE)
    signals["Destination"] = signals["routing_destination"].map(lambda value: label(DESTINATION_LABELS, value))
    signals["Owner role"] = signals["owner_role"].map(lambda value: label(ROLE_LABELS, value))
    signals["Signal"] = signals["signal_type"].map(lambda value: label(SIGNAL_LABELS, value))

    left, right = st.columns(2)
    with left:
        st.subheader("Signals by destination")
        stacked = (
            signals.groupby(["Destination", "priority"], as_index=False)
            .size()
            .rename(columns={"size": "signals"})
        )
        fig = go.Figure()
        for priority in ["P1", "P2", "P3"]:
            part = stacked[stacked["priority"] == priority]
            fig.add_bar(
                name=PRIORITY_LABELS[priority],
                x=part["signals"],
                y=part["Destination"],
                orientation="h",
                marker_color=PRIORITY_COLORS[priority],
            )
        fig.update_layout(barmode="stack")
        st.plotly_chart(chart_layout(fig, 340), width="stretch")
    with right:
        st.subheader("Signals by owner role")
        roles = (
            signals.groupby("Owner role", as_index=False)
            .size()
            .rename(columns={"size": "signals"})
            .sort_values("signals", ascending=False)
        )
        fig = go.Figure(go.Bar(x=roles["Owner role"], y=roles["signals"], marker_color=TEAL))
        st.plotly_chart(chart_layout(fig, 340), width="stretch")

    owners = ["All"] + sorted(signals["owner"].dropna().astype(str).unique().tolist())
    owner = st.selectbox("Owner", owners)
    view = signals if owner == "All" else signals[signals["owner"] == owner]
    table = pd.DataFrame(
        {
            "Urgency": view["priority"].map(lambda value: PRIORITY_LABELS.get(str(value), str(value))),
            "Signal": view["Signal"],
            "Account": view["canonical_account_name"],
            "Owner": view["owner"],
            "Owner role": view["Owner role"],
            "Follow up by": pd.to_datetime(view["sla_deadline"], errors="coerce"),
            "Follow-up status": [
                _followup_status_label(status, rep)
                for status, rep in zip(view["followup_status"], view["followup_rep"], strict=True)
            ],
            "Destination": view["Destination"],
            "Why it routed": view["why_routed"].map(_readable_why),
        }
    )
    st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        column_config={
            "Urgency": st.column_config.TextColumn(
                "Urgency",
                help="Urgent means same-day follow-up. Soon is the next few days. Watch can wait.",
            ),
            "Follow up by": st.column_config.DateColumn(
                "Follow up by",
                format="MMM D, YYYY",
                help="The date the owner should follow up.",
            ),
            "Follow-up status": st.column_config.TextColumn(
                "Follow-up status",
                help="Preview Salesforce task for an urgent signal, including the Wardline rep name. No live CRM write happens here.",
            ),
            "Why it routed": st.column_config.TextColumn("Why it routed", width=1280),
        },
    )


VALUE_LABELS = {
    "opportunity": "Opportunity",
    "customer": "Customer",
    "lead": "Lead",
    "SQL": "SQL",
    "MQL": "MQL",
}


def _display_patch_value(field: object, value: object) -> str:
    text = "" if value is None else str(value)
    if str(field) == "contract_value":
        try:
            return money(float(text))
        except ValueError:
            return text
    return VALUE_LABELS.get(text, text)


def _readable_drivers(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return "None"
    parts = []
    for raw in str(value).split("|"):
        if raw.startswith("open_setup_tickets>="):
            parts.append(f"{raw.split('=', 1)[1]} or more open setup tickets")
        elif raw.startswith("open_setup_tickets="):
            count = raw.split("=", 1)[1]
            noun = "ticket" if count == "1" else "tickets"
            parts.append(f"{count} open setup {noun}")
        elif raw.startswith("scan_drop_ratio="):
            ratio = float(raw.split("=", 1)[1])
            parts.append(f"Scan volume at {ratio:.0%} of baseline")
        elif raw == "marcus_health_red":
            parts.append("Tracker marked red")
        elif raw == "onboarding_blocked":
            parts.append("Onboarding blocked")
        elif raw == "renewal_in_40_70_days":
            parts.append("Renewal in 40 to 70 days")
        else:
            parts.append(raw.replace("_", " "))
    return "; ".join(parts)


def _readable_why(text: object) -> str:
    rendered = str(text)
    replacements = {
        "net_new_prospect": "Net new prospect",
        **SIGNAL_LABELS,
        **DESTINATION_LABELS,
        "paying_customer": "paying customer",
        "open_opportunity": "open opportunity",
        "prospect": "prospect",
    }
    for raw, pretty in replacements.items():
        rendered = rendered.replace(raw, pretty)
    return rendered


def render_patches(db_path: str) -> None:
    render_view_caption("patches")
    st.caption(
        "How to read this: each row is a proposed CRM field change. "
        "Before is the current value. After is the value Wardline trusts. "
        "Approve or Reject writes a local log only. Demo mode never sends a CRM write. "
        "A stale fix means the live Salesforce value no longer matched the before value that was approved."
    )
    patches = cached_patches(db_path, _approval_count(db_path)).copy()
    names = cached_account_names(db_path)
    patches["Account"] = patches["canonical_domain"].map(lambda domain: names.get(str(domain), str(domain)))
    summary = (
        patches.groupby(["target_system", "field", "reason"], as_index=False)
        .size()
        .rename(columns={"size": "Patches"})
    )
    summary_view = pd.DataFrame(
        {
            "Target system": summary["target_system"].map(lambda value: label(SYSTEM_LABELS, value)),
            "Field": summary["field"].map(lambda value: label(FIELD_LABELS, value)),
            "Reason": summary["reason"].map(lambda value: label(PATCH_REASON_LABELS, value)),
            "Proposed fixes": summary["Patches"],
        }
    ).sort_values("Proposed fixes", ascending=False)
    st.subheader("Proposed fixes by target system and reason")
    st.dataframe(summary_view, width="stretch", hide_index=True)

    systems = ["All"] + sorted(patches["target_system"].dropna().astype(str).unique().tolist())
    system = st.selectbox(
        "Target system",
        systems,
        format_func=lambda value: "All" if value == "All" else label(SYSTEM_LABELS, value),
    )
    view = patches if system == "All" else patches[patches["target_system"] == system]
    page_size = 10
    total_pages = max(1, (len(view) + page_size - 1) // page_size)
    page = st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1)
    start = (int(page) - 1) * page_size
    page_rows = view.iloc[start : start + page_size]

    table = pd.DataFrame(
        {
            "Account": page_rows["Account"],
            "Fix": page_rows["patch_id"].map(short_patch_id),
            "System": page_rows["target_system"].map(lambda value: label(SYSTEM_LABELS, value)),
            "Field": page_rows["field"].map(lambda value: label(FIELD_LABELS, value)),
            "Before": [
                _display_patch_value(field, value)
                for field, value in zip(page_rows["field"], page_rows["before_value"])
            ],
            "After": [
                _display_patch_value(field, value)
                for field, value in zip(page_rows["field"], page_rows["after_value"])
            ],
            "Reason": page_rows["reason"].map(lambda value: label(PATCH_REASON_LABELS, value)),
            "Latest decision": page_rows["latest_decision"].replace("", "None"),
        }
    )
    st.dataframe(table, width="stretch", hide_index=True)

    stale = cached_stale_patches(db_path, _approval_count(db_path))
    st.subheader("Stale fixes")
    st.caption(
        "These Salesforce patches were not written. The live field value no longer matched "
        "the before value stored with the approval. Review the live value, then approve again."
    )
    if stale.empty:
        st.info("No stale fixes.")
    else:
        stale_view = stale.copy()
        stale_view["Account"] = stale_view["canonical_domain"].map(
            lambda domain: names.get(str(domain), str(domain))
        )
        st.dataframe(
            pd.DataFrame(
                {
                    "Account": stale_view["Account"],
                    "Fix": stale_view["patch_id"].map(short_patch_id),
                    "Field": stale_view["field"].map(lambda value: label(FIELD_LABELS, value)),
                    "Approved before": [
                        _display_patch_value(field, value)
                        for field, value in zip(stale_view["field"], stale_view["before_value"])
                    ],
                    "Live value": [
                        _display_patch_value(field, value)
                        for field, value in zip(stale_view["field"], stale_view["live_value"])
                    ],
                    "After": [
                        _display_patch_value(field, value)
                        for field, value in zip(stale_view["field"], stale_view["after_value"])
                    ],
                    "Reason": stale_view["stale_reason"].replace("", "Live value changed").replace(
                        "STALE_LIVE_VALUE", "Live value changed"
                    ),
                }
            ),
            width="stretch",
            hide_index=True,
        )

    choices = {
        f"{row.Account} · {label(FIELD_LABELS, row.field)} · {short_patch_id(row.patch_id)}": row
        for row in page_rows.itertuples(index=False)
    }
    if choices:
        selected_label = st.selectbox("Proposed fix to decide", list(choices))
        selected = choices[selected_label]
        before, after = st.columns(2)
        before.markdown(f"**Before**  \n{_display_patch_value(selected.field, selected.before_value)}")
        after.markdown(f"**After**  \n{_display_patch_value(selected.field, selected.after_value)}")
        st.caption(
            f"Reason: {label(PATCH_REASON_LABELS, selected.reason)}. "
            f"Trusted system: {label(SYSTEM_LABELS, selected.system_of_record)}."
        )
        approve, reject = st.columns(2)
        if approve.button("Approve", key=f"approve-{selected.patch_id}"):
            record_approval(selected.patch_id, "approved", Path(db_path))
            st.cache_data.clear()
            st.rerun()
        if reject.button("Reject", key=f"reject-{selected.patch_id}"):
            record_approval(selected.patch_id, "rejected", Path(db_path))
            st.cache_data.clear()
            st.rerun()

    st.subheader("Approvals log")
    st.caption("Append-only. A later decision adds a row. Nothing is sent to a CRM.")
    log = cached_approvals(db_path, _approval_count(db_path))
    if log.empty:
        st.info("No decisions yet. Approve or reject a proposed fix above to see it here.")
    else:
        shown = log.copy()
        patch_accounts = patches.set_index("patch_id")["Account"].to_dict()
        shown["Account"] = shown["patch_id"].map(lambda patch_id: patch_accounts.get(patch_id, short_patch_id(patch_id)))
        shown["Fix"] = shown["patch_id"].map(short_patch_id)
        shown["Decided"] = pd.to_datetime(shown["decided_at"], errors="coerce")
        st.dataframe(
            shown[["Decided", "Account", "Fix", "decision", "actor", "expected_before_value", "note"]].rename(
                columns={
                    "decision": "Decision",
                    "actor": "Actor",
                    "expected_before_value": "Approved before",
                    "note": "Note",
                }
            ),
            width="stretch",
            hide_index=True,
            column_config={"Decided": st.column_config.DatetimeColumn("Decided", format="MMM D, YYYY")},
        )


def _approval_count(db_path: str) -> int:
    return int(len(approval_log(Path(db_path))))


def render_quality() -> None:
    render_view_caption("quality")
    st.caption(
        "How to read this: each row is one named check on the processed pipeline outputs. "
        "A fail means a headline number moved or a row left the funnel without a reason."
    )
    report = cached_quality()
    passed = report["gate_count"] - report["failed_count"]
    cols = st.columns(2)
    cols[0].metric("Checks passed", f"{passed}/{report['gate_count']}")
    cols[1].metric("Result", "Pass" if report["passed"] else "Fail")
    rows = [
        {
            "Check": label(GATE_LABELS, gate["name"]),
            "Expected": money(gate["expected"]) if gate["name"] in MONEY_GATES else str(gate["expected"]),
            "Actual": money(gate["actual"]) if gate["name"] in MONEY_GATES else str(gate["actual"]),
            "Result": "Pass" if gate["pass"] else "Fail",
        }
        for gate in report["gates"]
    ]
    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
        height=640,
        column_config={
            "Expected": st.column_config.TextColumn("Expected", width="medium"),
            "Actual": st.column_config.TextColumn("Actual", width="medium"),
        },
    )


def render_health(db_path: str) -> None:
    render_view_caption("health")
    st.caption(
        "How to read this: Red and Yellow customers need a customer success look before renewal. "
        "Drivers name the tickets, scan drop, or onboarding block behind the score. "
        "All shows every scored customer, including Green."
    )
    health = cached_health(db_path)
    left, right = st.columns(2)
    with left:
        st.subheader("Customers by health")
        counts = health["health_score"].value_counts().reindex(["Red", "Yellow", "Green"]).fillna(0)
        fig = go.Figure(
            go.Bar(
                x=counts.index.tolist(),
                y=counts.tolist(),
                marker_color=[HEALTH_COLORS[name] for name in counts.index],
                text=counts.tolist(),
                textposition="outside",
            )
        )
        st.plotly_chart(chart_layout(fig, 320), width="stretch")
    with right:
        st.subheader("Yearly revenue at risk by customer success owner")
        by_csm = (
            health.groupby("csm", as_index=False)["true_arr_at_risk"]
            .sum()
            .sort_values("true_arr_at_risk", ascending=True)
        )
        fig = go.Figure(
            go.Bar(
                x=by_csm["true_arr_at_risk"],
                y=by_csm["csm"],
                orientation="h",
                marker_color=NAVY,
            )
        )
        fig.update_xaxes(tickprefix="$", separatethousands=True)
        laid_out = chart_layout(fig, 320)
        laid_out.update_layout(margin=dict(l=12, r=88, t=28, b=48))
        st.plotly_chart(laid_out, width="stretch")

    scores = ["All", "Red", "Yellow", "Green"]
    score = st.selectbox("Health", scores)
    view = health if score == "All" else health[health["health_score"] == score]
    table = pd.DataFrame(
        {
            "Account": view["canonical_account_name"],
            "Health": view["health_score"],
            "Customer success": view["csm"],
            "Plan": view["plan_tier"],
            "Renewal": pd.to_datetime(view["renewal_date"], errors="coerce"),
            "Yearly revenue at risk": view["true_arr_at_risk"],
            "Drivers": view["risk_drivers"].map(_readable_drivers),
        }
    )
    st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        column_config={
            "Renewal": st.column_config.DateColumn("Renewal", format="MMM D, YYYY"),
            "Yearly revenue at risk": st.column_config.NumberColumn(
                "Yearly revenue at risk",
                format="$%,.0f",
                help="Annual contract value tied to a red customer.",
            ),
            "Health": st.column_config.TextColumn("Health", width="small"),
            "Drivers": st.column_config.TextColumn("Drivers", width=780),
        },
    )


def render_daily() -> None:
    render_view_caption("daily")
    st.caption(
        "How to read this: each run is one as-of date. "
        "New is work that had not been seen before. Skipped is work already processed. "
        "A rerun of the same day should skip the old rows and add no duplicate alerts or fixes."
    )
    runs, stats, source = daily_run_history()
    if source == "bundled":
        st.caption("The local run history is empty, so this view shows the bundled dry-run example.")
    elif source == "empty":
        st.info("No daily runs yet. Run python3 scripts/run_daily.py --as-of 2026-12-22 to record one.")
        return
    if runs.empty:
        st.info("No daily runs yet.")
        return
    history = pd.DataFrame(
        {
            "As of": runs["as_of"],
            "Status": runs["status"],
            "Started": pd.to_datetime(runs["started_at"], errors="coerce"),
            "Finished": pd.to_datetime(runs["finished_at"], errors="coerce"),
            "Alerts": runs["alerts"],
            "Proposed fixes": runs["patches"],
            "Errors": runs["errors"].fillna(""),
        }
    )
    if "duration_seconds" in runs.columns:
        history.insert(3, "Duration seconds", runs["duration_seconds"])
    if "rows_in" in runs.columns:
        history.insert(4, "Rows in", runs["rows_in"])
    st.subheader("Run history")
    st.dataframe(history, width="stretch", hide_index=True)
    if stats.empty:
        return
    st.subheader("New versus skipped by day")
    view = stats.copy()
    if "as_of" not in view.columns and "run_id" in runs.columns:
        view = view.merge(runs[["run_id", "as_of"]], on="run_id", how="left")
    table = pd.DataFrame(
        {
            "As of": view.get("as_of", ""),
            "Build": view["build_name"],
            "Rows in": view["rows_in"],
            "New": view["rows_new"],
            "Changed": view["rows_changed"],
            "Skipped": view["rows_skipped"],
            "Alerts": view["alerts"],
            "Proposed fixes": view["patches"],
        }
    )
    st.dataframe(table, width="stretch", hide_index=True)


def render_system_health() -> None:
    render_view_caption("system")
    st.caption(
        "How to read this: Pass means the check is inside its window. "
        "Warn means someone should look today. Fail means the daily job should stop and the runbook link is the next step. "
        "These checks work on any day. The Quality tab still shows the day 0 fixed synthetic totals."
    )
    report, source = system_health_report()
    if source == "bundled":
        st.caption("The local state store is empty, so this view shows the bundled health example.")
    elif source == "empty":
        st.info("No health checks yet. Run python3 scripts/run_daily.py --as-of 2026-12-22 to record one.")
        return
    checks = report.get("checks") or []
    cols = st.columns(3)
    cols[0].metric("Fail", int(report.get("fail_count") or 0))
    cols[1].metric("Warn", int(report.get("warn_count") or 0))
    cols[2].metric("Result", "Pass" if report.get("passed", True) else "Fail")
    if report.get("run_id"):
        st.caption(f"Latest run ID: {report['run_id']}")
    rows = [
        {
            "Check": str(check.get("name") or check.get("check_name") or ""),
            "Result": str(check.get("status") or "").capitalize(),
            "Detail": str(check.get("detail") or ""),
            "Runbook": str(check.get("runbook") or ""),
        }
        for check in checks
    ]
    st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
        column_config={
            "Runbook": st.column_config.LinkColumn("Runbook", display_text="Open runbook section"),
        },
    )


def main() -> None:
    render_sidebar()
    st.title("Wardline GTM Engine")
    st.write(
        "This app reads the local warehouse built from the synthetic Wardline pack. "
        "No HubSpot, Salesforce, or Apollo keys are required."
    )
    db_path = load_warehouse()
    overview, outbound, signals, patches, health, quality, daily, system = st.tabs(
        [
            "Overview",
            "Outbound funnel",
            "Routed signals",
            "CRM patch plan",
            "Churn health",
            "Quality",
            "Daily runs",
            "System health",
        ]
    )
    with overview:
        render_overview(db_path)
    with outbound:
        render_outbound(db_path)
    with signals:
        render_signals(db_path)
    with patches:
        render_patches(db_path)
    with health:
        render_health(db_path)
    with quality:
        render_quality()
    with daily:
        render_daily()
    with system:
        render_system_health()


if __name__ == "__main__":
    main()
