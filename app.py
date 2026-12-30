"""Streamlit demo over the Wardline DuckDB warehouse. Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import DUCKDB_PATH
from wardline.demo import (
    approval_log,
    at_risk_customers,
    outbound_funnel,
    patch_plan,
    prepare_demo_warehouse,
    record_approval,
    routed_signals,
)
from wardline.quality import run_quality_gates

st.set_page_config(page_title="Wardline GTM demo", layout="wide")


@st.cache_resource
def load_warehouse() -> str:
    prepare_demo_warehouse(DUCKDB_PATH)
    return str(DUCKDB_PATH)


@st.cache_data
def cached_funnel(db_path: str) -> dict:
    return outbound_funnel(Path(db_path))


@st.cache_data
def cached_signals(db_path: str):
    return routed_signals(Path(db_path))


@st.cache_data
def cached_health(db_path: str):
    return at_risk_customers(Path(db_path))


def render_outbound(db_path: str) -> None:
    st.caption(
        "How to read this: start with rows in, then the drop reasons. "
        "The verified buyers are the only names a BDR should sequence. "
        "A collision means two reps own the same company."
    )
    funnel = cached_funnel(db_path)
    cols = st.columns(4)
    cols[0].metric("Rows in", funnel["rows_in"])
    cols[1].metric("Rows dropped", funnel["rows_dropped"])
    cols[2].metric("Verified buyers out", funnel["verified_buyers"])
    cols[3].metric("BDR collisions", funnel["bdr_collisions"])
    st.subheader("Rows dropped by reason code")
    st.dataframe(funnel["drop_counts"], width="stretch", hide_index=True)
    st.subheader("Verified buyers")
    buyers = funnel["buyers"][
        ["canonical_account_name", "canonical_domain", "email", "title", "bdr_owner", "icp_score"]
    ]
    st.dataframe(buyers, width="stretch", hide_index=True)


def render_signals(db_path: str) -> None:
    st.caption(
        "How to read this: each row is one buying signal. "
        "Owner and SLA say who acts and by when. "
        "Why it routed there is the rule that kept a customer out of cold outbound."
    )
    signals = cached_signals(db_path)
    owners = ["All"] + sorted(signals["owner"].dropna().astype(str).unique().tolist())
    owner = st.selectbox("Owner", owners)
    view = signals if owner == "All" else signals[signals["owner"] == owner]
    st.dataframe(
        view[
            [
                "priority",
                "signal_type",
                "canonical_account_name",
                "owner",
                "sla_deadline",
                "routing_destination",
                "why_routed",
            ]
        ],
        width="stretch",
        hide_index=True,
    )


def render_patches(db_path: str) -> None:
    st.caption(
        "How to read this: each patch is a proposed CRM field change. "
        "Before is the current value. After is the system-of-record value. "
        "Approve or Reject writes a local log only. Demo mode never sends a CRM write."
    )
    patches = patch_plan(Path(db_path))
    systems = ["All"] + sorted(patches["target_system"].dropna().astype(str).unique().tolist())
    system = st.selectbox("Target system", systems)
    view = patches if system == "All" else patches[patches["target_system"] == system]
    page_size = 10
    total_pages = max(1, (len(view) + page_size - 1) // page_size)
    page = st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1)
    start = (int(page) - 1) * page_size
    page_rows = view.iloc[start : start + page_size]

    for row in page_rows.itertuples(index=False):
        with st.container(border=True):
            st.markdown(
                f"**{row.patch_id}** · {row.canonical_domain} · {row.target_system} · {row.field}"
            )
            left, right = st.columns(2)
            left.write(f"Before: `{row.before_value}`")
            right.write(f"After: `{row.after_value}`")
            st.write(f"Reason: `{row.reason}` · system of record: `{row.system_of_record}`")
            if row.latest_decision:
                st.write(f"Latest decision: `{row.latest_decision}`")
            approve, reject = st.columns(2)
            if approve.button("Approve", key=f"approve-{row.patch_id}"):
                record_approval(row.patch_id, "approved", Path(db_path))
                st.rerun()
            if reject.button("Reject", key=f"reject-{row.patch_id}"):
                record_approval(row.patch_id, "rejected", Path(db_path))
                st.rerun()

    st.subheader("Approvals log")
    st.caption("Append-only. A later decision adds a row. Nothing is sent to a CRM.")
    st.dataframe(approval_log(Path(db_path)), width="stretch", hide_index=True)


def render_quality() -> None:
    st.caption(
        "How to read this: each row is one named check on the processed pipeline outputs. "
        "A fail means a headline number moved or a row left the funnel without a reason."
    )
    report = run_quality_gates()
    passed = report["gate_count"] - report["failed_count"]
    cols = st.columns(3)
    cols[0].metric("Gates passed", f"{passed}/{report['gate_count']}")
    cols[1].metric("Failed", report["failed_count"])
    cols[2].metric("Result", "Pass" if report["passed"] else "Fail")
    rows = [
        {
            "gate": gate["name"],
            "expected": gate["expected"],
            "actual": gate["actual"],
            "result": "PASS" if gate["pass"] else "FAIL",
        }
        for gate in report["gates"]
    ]
    st.dataframe(rows, width="stretch", hide_index=True)


def render_health(db_path: str) -> None:
    st.caption(
        "How to read this: Red and Yellow customers need a CS look before renewal. "
        "Drivers name the tickets, scan drop, or onboarding block behind the score."
    )
    health = cached_health(db_path)
    scores = ["All", "Red", "Yellow"]
    score = st.selectbox("Health score", scores)
    view = health if score == "All" else health[health["health_score"] == score]
    st.dataframe(
        view[
            [
                "canonical_account_name",
                "health_score",
                "csm",
                "renewal_date",
                "true_arr_at_risk",
                "risk_drivers",
            ]
        ],
        width="stretch",
        hide_index=True,
    )


def main() -> None:
    st.title("Wardline GTM demo")
    st.write(
        "This app reads the local DuckDB warehouse built from the synthetic Wardline pack. "
        "No HubSpot, Salesforce, or Apollo keys are required."
    )
    db_path = load_warehouse()
    outbound, signals, patches, health, quality = st.tabs(
        ["Outbound funnel", "Routed signals", "CRM patch plan", "Churn health", "Quality"]
    )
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


if __name__ == "__main__":
    main()
