"""Shared Streamlit UI helpers for session state and simulation controls."""

from __future__ import annotations

import streamlit as st

from dashboard.service import SmartWasteDashboardService


def get_dashboard_service() -> SmartWasteDashboardService:
    """Return the singleton SmartWasteDashboardService stored in session_state."""
    if "smartwaste_service" not in st.session_state:
        st.session_state["smartwaste_service"] = SmartWasteDashboardService()
    return st.session_state["smartwaste_service"]


def render_simulation_controls(service: SmartWasteDashboardService) -> None:
    """Render shared simulation control buttons in the sidebar."""
    st.sidebar.header("Simulation Controls")

    if st.sidebar.button("Run simulation", width="stretch", type="primary"):
        service.run_simulation()
        st.rerun()

    if st.sidebar.button("Generate new sensor readings", width="stretch"):
        service.generate_new_sensor_readings()
        st.rerun()

    if st.sidebar.button("Simulate vehicle breakdown", width="stretch"):
        service.simulate_vehicle_breakdown()
        st.rerun()

    if st.sidebar.button("Process waste", width="stretch"):
        service.process_waste()
        st.rerun()

    if st.sidebar.button("Reset simulation", width="stretch"):
        service.reset_simulation()
        st.rerun()

    st.sidebar.divider()
    st.sidebar.caption(f"Status: {service.last_status_message}")
