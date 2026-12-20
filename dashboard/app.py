"""Module 10: SmartWaste Streamlit Main Dashboard."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st

from dashboard.ui import get_dashboard_service, render_simulation_controls


st.set_page_config(
    page_title="SmartWaste Dashboard",
    page_icon="♻️",
    layout="wide",
)

service = get_dashboard_service()
render_simulation_controls(service)

st.title("SmartWaste Multi-Agent Dashboard")
st.caption(
    f"Town: {service.town.name} | "
    "Use the sidebar controls to run simulation cycles, inject failures, or process waste."
)

metrics = service.get_main_metrics()

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total bins", metrics["total_bins"])
col2.metric("Critical bins", metrics["critical_bins"])
col3.metric("Pending collection requests", metrics["pending_collection_requests"])
col4.metric(
    "Available vehicles",
    f"{metrics['available_vehicles']} / {metrics['total_vehicles']}",
)

col5, col6, col7 = st.columns(3)
col5.metric("Total waste collected (kg)", f"{metrics['total_waste_collected_kg']:.1f}")
col6.metric("Total fuel consumed (L)", f"{metrics['total_fuel_consumed_liters']:.2f}")
col7.metric("Fuel consumed per ton (L/t)", f"{metrics['fuel_consumed_per_ton']:.2f}")

st.caption(metrics["fuel_note"])

st.divider()
st.subheader("Citizen Reporting")

with st.form("citizen_complaint_form", clear_on_submit=False):
    complaint_text = st.text_area(
        "Submit a waste complaint",
        placeholder="e.g., The bin at the Bus Station is overflowing, please collect urgently!",
        height=90,
    )
    submitted = st.form_submit_button("Submit complaint")

if submitted:
    service.submit_citizen_complaint(complaint_text)

if service.last_citizen_report is not None:
    report = service.last_citizen_report
    st.markdown(f"**Workflow status:** `{report.get('status', 'unknown')}`")

    res_col1, res_col2 = st.columns(2)
    with res_col1:
        st.markdown("**Gemini extraction result**")
        if report.get("extracted_report") is not None:
            st.json(report["extracted_report"])
            if report.get("extraction_source"):
                st.caption(f"Extraction source: {report['extraction_source']}")
        elif report.get("extraction_error"):
            st.error(report["extraction_error"])
        else:
            st.info("No extraction data available.")

    with res_col2:
        st.markdown("**Validation result**")
        if report.get("validation_result") is not None:
            st.json(report["validation_result"])
        if report.get("is_valid"):
            st.success("Report validated and dispatched for collection.")
        elif report.get("clarification_message"):
            st.warning(report["clarification_message"])
