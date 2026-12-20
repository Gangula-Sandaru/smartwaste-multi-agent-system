"""End-to-end entry point demonstrating all ten SmartWaste modules."""

from agents import (
    BinSensorAgent,
    DynamicRouteFleetPlanner,
    LandfillDiversionAgent,
)
from agents.bin_sensor_agent import create_sample_sensor_readings
from ai_workflow import CitizenReportWorkflow
from communication import MessageBus
from dashboard import SmartWasteDashboardService
from environment.sample_data import create_sample_town
from services import FuelService, GeminiService
from simulation import VehicleSimulator


def main() -> None:
    """Run an end-to-end simulation across Modules 1 through 10."""
    # 1. Models & Environment
    town = create_sample_town()
    print(f"=== 1. Town Environment: {town.name} ===")
    print(
        f"Loaded {len(town.get_all_bins())} bins and "
        f"{len(town.get_all_vehicles())} vehicles."
    )
    for bin_obj in town.get_all_bins():
        print(
            f"  - {bin_obj.bin_id} ({bin_obj.location}): "
            f"{bin_obj.current_waste_kg}/{bin_obj.waste_capacity_kg} kg "
            f"[{bin_obj.waste_type.value}, {bin_obj.status.value}]"
        )

    # 2. Communication Bus & 3. Bin Sensor Agent
    bus = MessageBus()
    sensor_agent = BinSensorAgent(town=town, message_bus=bus)
    cycle_result = sensor_agent.run_cycle(create_sample_sensor_readings())

    print("\n=== 2 & 3. Bin Sensor Agent + MessageBus ===")
    print(f"Collection requests sent: {len(cycle_result['requests_sent'])}")
    print(f"Abnormal sensor alerts: {len(cycle_result['abnormal_alerts'])}")
    for alert in cycle_result["abnormal_alerts"]:
        print(f"  ! Alert: {alert.data['bin_id']} -> {alert.data['reason']}")

    # 4, 5 & 9. Gemini Citizen Reporting + Validation + LangGraph Workflow
    gemini_service = GeminiService()
    workflow = CitizenReportWorkflow(
        town=town,
        gemini_service=gemini_service,
        message_bus=bus,
    )
    sample_complaints = [
        "The bin at the Hospital is overflowing, please collect urgently!",
        "Something looks weird over there.",
    ]

    print("\n=== 4, 5 & 9. LangGraph Citizen Reporting Workflow ===")
    for complaint in sample_complaints:
        wf_result = workflow.run(complaint)
        print(f"  Citizen: {complaint}")
        print(
            f"  Path: {' -> '.join(wf_result['node_trace'])} | "
            f"Status: {wf_result['status']}"
        )
        if wf_result.get("confirmation_message"):
            print(f"  Assistant: {wf_result['confirmation_message']}")
        elif wf_result.get("clarification_message"):
            print(f"  Assistant:\n{wf_result['clarification_message']}")
            follow_up = "At the bus station. Garbage is overflowing."
            print(f"  Citizen: {follow_up}")
            follow_up_result = workflow.run(
                follow_up,
                previous_report=wf_result.get("extracted_report"),
                conversation_history=[
                    {"role": "user", "content": complaint},
                    {"role": "assistant", "content": wf_result["clarification_message"]},
                ],
            )
            print(
                f"  Path: {' -> '.join(follow_up_result['node_trace'])} | "
                f"Status: {follow_up_result['status']}"
            )
            if follow_up_result.get("confirmation_message"):
                print(f"  Assistant:\n{follow_up_result['confirmation_message']}")
        if wf_result.get("collection_request"):
            req = wf_result["collection_request"]
            print(
                f"  -> Dispatched {req['bin_id']} @ {req['location']} "
                f"(priority={req['priority']})"
            )

    # 6. Dynamic Route Fleet Planner (OR-Tools CVRP)
    fleet_planner = DynamicRouteFleetPlanner(town=town, message_bus=bus)
    plan = fleet_planner.plan_routes()

    print("\n=== 6. Dynamic Route Fleet Planner (OR-Tools CVRP) ===")
    print(f"Total planned distance: {plan['total_route_distance_km']} km")
    print(f"Total estimated load:   {plan['total_estimated_load_kg']} kg")
    for assignment in plan["vehicle_assignments"]:
        stops = " -> ".join(
            f"{s['bin_id']}@{s['location']}" for s in assignment["ordered_stops"]
        )
        print(
            f"  Vehicle {assignment['vehicle_id']}: {stops} "
            f"({assignment['total_distance_km']} km, "
            f"{assignment['estimated_load_kg']} kg)"
        )
    if plan["unassigned_requests"]:
        print(f"  Unassigned requests: {plan['unassigned_requests']}")

    # 7. Vehicle & Fuel Simulation
    simulator = VehicleSimulator(
        town=town,
        fuel_service=FuelService(),
        message_bus=bus,
        fleet_planner=fleet_planner,
    )
    sim_result = simulator.simulate_routes(plan_result=plan)

    print("\n=== 7. Vehicle & Fuel Simulation ===")
    print(f"Distance travelled: {sim_result['total_distance_travelled_km']} km")
    print(f"Waste collected:    {sim_result['total_waste_collected_kg']} kg")
    print(
        f"Fuel consumed:      {sim_result['total_fuel_consumed_liters']} L "
        f"({sim_result['fuel_note']})"
    )
    for v_res in sim_result["vehicle_results"]:
        print(
            f"  {v_res['vehicle_id']} | Status: {v_res['status']} | "
            f"Remaining cap: {v_res['remaining_capacity_kg']} kg"
        )

    # 8. Landfill Diversion Agent
    diversion_agent = LandfillDiversionAgent(message_bus=bus)
    bin_waste_types = {
        b.bin_id: b.waste_type.value for b in town.get_all_bins()
    }
    collected_batches = []
    current_sim = sim_result
    while current_sim is not None:
        for v_res in current_sim.get("vehicle_results", []):
            for stop in v_res.get("completed_stops", []):
                collected_kg = float(stop.get("collected_kg", 0.0))
                if collected_kg > 0:
                    bin_id = stop["bin_id"]
                    collected_batches.append(
                        {
                            "category": bin_waste_types.get(bin_id, "other"),
                            "weight_kg": collected_kg,
                            "source_bin_id": bin_id,
                        }
                    )
        current_sim = current_sim.get("reassigned_simulation")
    diversion_report = diversion_agent.process_collected_waste(collected_batches)

    print("\n=== 8. Landfill Diversion Agent ===")
    print(f"Total collected: {diversion_report['total_collected_kg']} kg")
    print(f"Composted:       {diversion_report['composted_kg']} kg")
    print(f"Recycled:        {diversion_report['recycled_kg']} kg")
    print(f"Landfill:        {diversion_report['landfill_kg']} kg")
    print(f"Diversion rate:  {diversion_report['diversion_rate_pct']}%")

    # 10. SmartWaste Streamlit Dashboard Service
    dashboard_service = SmartWasteDashboardService()
    dashboard_service.run_simulation()
    dashboard_service.process_waste()
    dash_metrics = dashboard_service.get_main_metrics()
    perf = dashboard_service.get_performance_data()

    print("\n=== 10. SmartWaste Dashboard Service ===")
    print(
        f"Bins: {dash_metrics['total_bins']} | "
        f"Critical: {dash_metrics['critical_bins']} | "
        f"Available vehicles: {dash_metrics['available_vehicles']}/{dash_metrics['total_vehicles']}"
    )
    print(
        f"Collected: {dash_metrics['total_waste_collected_kg']} kg | "
        f"Fuel: {dash_metrics['total_fuel_consumed_liters']} L | "
        f"Fuel/ton: {dash_metrics['fuel_consumed_per_ton']} L/t"
    )
    print(
        f"Baseline vs Optimised distance: "
        f"{perf['baseline']['distance_travelled_km']} km -> "
        f"{perf['optimised']['distance_travelled_km']} km "
        f"(saved {perf['savings']['distance_saved_km']} km)"
    )
    print("Launch UI: streamlit run dashboard/app.py")


if __name__ == "__main__":
    main()
