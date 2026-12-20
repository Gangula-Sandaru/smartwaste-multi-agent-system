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

def _format_label(value: object, fallback: str = "Unknown") -> str:
    """Convert snake_case or raw values into clean human-readable labels."""
    if value is None:
        return fallback
    text = str(value).strip()
    if not text:
        return fallback
    return text.replace("_", " ").capitalize()


st.title("SmartWaste Multi-Agent Dashboard")
st.caption(
    f"Town: {service.town.name} | "
    "Use the sidebar controls to run simulation cycles, inject failures, or process waste."
)

metrics = service.get_main_metrics()

with st.container(border=True):
    st.subheader("System Overview")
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

with st.container(border=True):
    st.subheader("Citizen Reporting")

    if service.citizen_conversation:
        for msg in service.citizen_conversation:
            with st.chat_message(msg["role"]):
                content = str(msg.get("content", ""))
                st.markdown(content.replace("\n", "  \n"))

    prompt_label = (
        "Clarify your report"
        if service.awaiting_clarification
        else "Submit a waste complaint"
    )
    prompt_placeholder = (
        "e.g., At the bus station. Garbage is overflowing."
        if service.awaiting_clarification
        else "e.g., Something looks weird over there. / The bin at the Bus Station is overflowing!"
    )
    submit_label = (
        "Send reply" if service.awaiting_clarification else "Submit complaint"
    )

    with st.form("citizen_complaint_form", clear_on_submit=True):
        complaint_text = st.text_area(
            prompt_label,
            placeholder=prompt_placeholder,
            height=90,
        )
        btn_col1, btn_col2 = st.columns([1, 4])
        with btn_col1:
            submitted = st.form_submit_button(submit_label, type="primary")
        with btn_col2:
            reset_chat = st.form_submit_button("New conversation")

    if reset_chat:
        service.clear_citizen_conversation()
        st.rerun()

    if submitted:
        service.submit_citizen_complaint(complaint_text)
        st.rerun()

    if service.last_citizen_report is not None:
        report = service.last_citizen_report
        extracted = report.get("extracted_report") or {}
        validation = report.get("validation_result") or {}
        collection_req = report.get("collection_request") or validation.get("collection_request") or {}

        if report.get("extraction_error"):
            st.error(report["extraction_error"])
        elif report.get("is_valid"):
            st.success(
                report.get("confirmation_message")
                or "Report validated and dispatched for collection."
            )
        elif report.get("clarification_message"):
            st.warning(report["clarification_message"])
        else:
            st.info(f"Workflow status: {_format_label(report.get('status'))}")

        res_col1, res_col2 = st.columns(2)
        with res_col1:
            st.markdown("**Extracted Details**")
            if extracted:
                st.markdown(
                    "\n".join(
                        [
                            f"- **Location:** {extracted.get('location', 'Unknown')}",
                            f"- **Problem:** {_format_label(extracted.get('problem'))}",
                            f"- **Urgency:** {_format_label(extracted.get('urgency'))}",
                            f"- **Request type:** {_format_label(extracted.get('request_type'))}",
                            f"- **Source:** `{report.get('extraction_source', 'unknown')}`",
                        ]
                    )
                )
            else:
                st.caption("No extraction data available.")

        with res_col2:
            st.markdown("**Dispatch & Validation**")
            dispatch_lines = [
                f"- **Status:** {_format_label(report.get('status'))}",
                f"- **Valid:** {'Yes' if report.get('is_valid') else 'No'}",
            ]
            if collection_req:
                if collection_req.get("bin_id"):
                    dispatch_lines.append(f"- **Target bin:** `{collection_req['bin_id']}`")
                if collection_req.get("priority"):
                    dispatch_lines.append(f"- **Priority:** `{collection_req['priority']}`")
            st.markdown("\n".join(dispatch_lines))

        with st.expander("Technical details (raw JSON)", expanded=False):
            raw_col1, raw_col2 = st.columns(2)
            with raw_col1:
                st.caption("Gemini extraction result")
                st.json(extracted or {})
            with raw_col2:
                st.caption("Validation result")
                st.json(validation or {})
