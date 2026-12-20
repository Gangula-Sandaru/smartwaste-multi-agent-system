"""Page 1: Bin Monitoring."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st

from dashboard.ui import get_dashboard_service, render_simulation_controls


st.set_page_config(page_title="Bin Monitoring - SmartWaste", layout="wide")

service = get_dashboard_service()
render_simulation_controls(service)

st.title("Bin Monitoring")
st.caption("Live bin fill levels, locations, waste quantities, and collection status.")

bins_data = service.get_bin_monitoring_data()
df = pd.DataFrame(bins_data)

if df.empty:
    st.info("No bins registered in the town.")
else:
    st.subheader("Fill Levels by Bin (%)")
    chart_df = df.set_index("bin_id")[["fill_percentage"]].rename(
        columns={"fill_percentage": "Fill Level (%)"}
    )
    st.bar_chart(chart_df)

    st.subheader("Bin Details")
    formatted_df = df.copy()
    formatted_df["waste_type"] = formatted_df["waste_type"].astype(str).str.title()
    formatted_df["status"] = (
        formatted_df["status"].astype(str).str.replace("_", " ").str.title()
    )
    formatted_df["collection_requested"] = formatted_df["collection_requested"].map(
        lambda val: "Yes" if bool(val) else "No"
    )
    formatted_df["current_waste_kg"] = formatted_df["current_waste_kg"].round(1)
    formatted_df["waste_capacity_kg"] = formatted_df["waste_capacity_kg"].round(1)
    formatted_df["fill_percentage"] = formatted_df["fill_percentage"].round(1)

    display_df = formatted_df.rename(
        columns={
            "bin_id": "Bin ID",
            "location": "Location",
            "waste_type": "Waste Type",
            "current_waste_kg": "Current Waste (kg)",
            "waste_capacity_kg": "Capacity (kg)",
            "fill_percentage": "Fill Level (%)",
            "status": "Collection Status",
            "collection_requested": "Request Pending",
        }
    )
    st.dataframe(display_df, width="stretch", hide_index=True)
