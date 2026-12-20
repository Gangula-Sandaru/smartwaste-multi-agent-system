"""Page 3: Landfill Diversion."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st

from dashboard.ui import get_dashboard_service, render_simulation_controls


st.set_page_config(page_title="Landfill Diversion - SmartWaste", layout="wide")

service = get_dashboard_service()
render_simulation_controls(service)

st.title("Landfill Diversion")
st.caption("Waste stream breakdown across organic, recycled, composted, and landfill destinations.")

data = service.get_landfill_diversion_data()

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Organic waste (kg)", f"{data['organic_waste_kg']:.1f}")
c2.metric("Recycled waste (kg)", f"{data['recycled_waste_kg']:.1f}")
c3.metric("Composted waste (kg)", f"{data['composted_waste_kg']:.1f}")
c4.metric("Landfill waste (kg)", f"{data['landfill_waste_kg']:.1f}")
c5.metric("Diversion percentage", f"{data['diversion_percentage']:.1f}%")

if data["pending_buffer_kg"] > 0:
    st.info(
        f"{data['pending_buffer_kg']:.1f} kg of collected waste is waiting to be processed. "
        "Click 'Process waste' in the sidebar to route it."
    )

chart_df = pd.DataFrame(
    {
        "Destination": ["Composted", "Recycled", "Landfill"],
        "Weight (kg)": [
            data["composted_waste_kg"],
            data["recycled_waste_kg"],
            data["landfill_waste_kg"],
        ],
    }
).set_index("Destination")

st.subheader("Processed Waste Distribution (kg)")
st.bar_chart(chart_df)
