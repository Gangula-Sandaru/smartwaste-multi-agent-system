"""Page 2: Fleet Management."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st

from dashboard.ui import get_dashboard_service, render_simulation_controls


st.set_page_config(page_title="Fleet Management - SmartWaste", layout="wide")

service = get_dashboard_service()
render_simulation_controls(service)

st.title("Fleet Management")
st.caption("Vehicle availability, capacity, current routes, distance, and fuel consumption.")

fleet = service.get_fleet_management_data()
vehicles = fleet["vehicles"]

available_count = sum(1 for v in vehicles if v["available"])
c1, c2, c3 = st.columns(3)
c1.metric("Available vehicles", f"{available_count} / {len(vehicles)}")
c2.metric("Total route distance (km)", f"{fleet['total_planned_distance_km']:.2f}")
c3.metric("Total fuel consumed (L)", f"{fleet['total_simulated_fuel_liters']:.2f}")

st.caption(fleet["fuel_note"])

df = pd.DataFrame(vehicles)
if df.empty:
    st.info("No vehicles registered in the fleet.")
else:
    formatted_df = df.copy()
    formatted_df["available"] = formatted_df["available"].map(
        lambda val: "Yes" if bool(val) else "No"
    )
    formatted_df["status"] = (
        formatted_df["status"].astype(str).str.replace("_", " ").str.title()
    )
    formatted_df["current_route"] = formatted_df["current_route"].map(
        lambda route: " → ".join(route) if isinstance(route, list) and route else (route or "—")
    )
    formatted_df["current_load_kg"] = formatted_df["current_load_kg"].round(1)
    formatted_df["capacity_kg"] = formatted_df["capacity_kg"].round(1)
    formatted_df["available_capacity_kg"] = formatted_df["available_capacity_kg"].round(1)
    formatted_df["route_distance_km"] = formatted_df["route_distance_km"].round(2)
    formatted_df["fuel_consumed_liters"] = formatted_df["fuel_consumed_liters"].round(2)

    display_df = formatted_df.rename(
        columns={
            "vehicle_id": "Vehicle ID",
            "available": "Available",
            "status": "Status",
            "current_location": "Location",
            "current_load_kg": "Current Load (kg)",
            "capacity_kg": "Capacity (kg)",
            "available_capacity_kg": "Remaining Capacity (kg)",
            "current_route": "Current Route",
            "route_distance_km": "Route Distance (km)",
            "fuel_consumed_liters": "Fuel Consumed (L)",
        }
    )
    st.dataframe(display_df, width="stretch", hide_index=True)

    st.subheader("Fuel Consumption & Route Distance by Vehicle")
    chart_df = df.set_index("vehicle_id")[
        ["route_distance_km", "fuel_consumed_liters"]
    ].rename(
        columns={
            "route_distance_km": "Route Distance (km)",
            "fuel_consumed_liters": "Fuel Consumed (L)",
        }
    )
    st.bar_chart(chart_df)
