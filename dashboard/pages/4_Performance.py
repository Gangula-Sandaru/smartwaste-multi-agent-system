"""Page 4: Performance."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st

from dashboard.ui import get_dashboard_service, render_simulation_controls


st.set_page_config(page_title="Performance - SmartWaste", layout="wide")

service = get_dashboard_service()
render_simulation_controls(service)

st.title("Performance")
st.caption("Fuel efficiency, distance travelled, waste collected, and baseline versus optimised comparison.")

perf = service.get_performance_data()
opt = perf["optimised"]
base = perf["baseline"]
savings = perf["savings"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Fuel consumption per ton (L/t)", f"{opt['fuel_per_ton_liters']:.2f}")
c2.metric("Distance travelled (km)", f"{opt['distance_travelled_km']:.2f}")
c3.metric("Waste collected (kg)", f"{opt['waste_collected_kg']:.1f}")
c4.metric(
    "Distance saved vs baseline (km)",
    f"{savings['distance_saved_km']:.2f}",
    delta=f"-{savings['fuel_saved_liters']:.2f} L fuel" if savings["fuel_saved_liters"] > 0 else None,
)

st.caption(perf["fuel_note"])

st.subheader("Baseline vs Optimised Performance")
comparison_df = pd.DataFrame(
    [
        {
            "Metric": "Distance travelled (km)",
            "Baseline": base["distance_travelled_km"],
            "Optimised": opt["distance_travelled_km"],
        },
        {
            "Metric": "Fuel consumed (L)",
            "Baseline": base["fuel_consumed_liters"],
            "Optimised": opt["fuel_consumed_liters"],
        },
        {
            "Metric": "Fuel per ton (L/t)",
            "Baseline": base["fuel_per_ton_liters"],
            "Optimised": opt["fuel_per_ton_liters"],
        },
    ]
)
st.dataframe(comparison_df, width="stretch", hide_index=True)

chart_df = comparison_df.set_index("Metric")[["Baseline", "Optimised"]]
st.bar_chart(chart_df)
