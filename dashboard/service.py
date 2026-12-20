"""Application service layer for the SmartWaste Streamlit Dashboard.

Coordinates existing agents, workflows, and simulation services without
embedding agent logic or OR-Tools calculations inside Streamlit pages.
"""

from __future__ import annotations

import random
from typing import Any

from agents import (
    BinSensorAgent,
    DynamicRouteFleetPlanner,
    LandfillDiversionAgent,
)
from agents.bin_sensor_agent import create_sample_sensor_readings
from ai_workflow import CitizenReportWorkflow
from communication import MessageBus
from environment import Town
from environment.sample_data import create_sample_town
from models import BinStatus, VehicleStatus
from services import FuelService, GeminiService, SIMULATED_FUEL_NOTE
from simulation import VehicleSimulator


class SmartWasteDashboardService:
    """Facade connecting the Streamlit UI to existing SmartWaste services."""

    def __init__(self, seed: int | None = None) -> None:
        """Initialize the simulation environment and all application agents."""
        self._rng = random.Random(seed)
        self.reset_simulation()

    def reset_simulation(self) -> dict[str, Any]:
        """Reset town, message bus, agents, and cumulative metrics."""
        self.town: Town = create_sample_town()
        self.bus: MessageBus = MessageBus()
        self.fuel_service: FuelService = FuelService()
        self.sensor_agent: BinSensorAgent = BinSensorAgent(
            town=self.town,
            message_bus=self.bus,
        )
        self.fleet_planner: DynamicRouteFleetPlanner = DynamicRouteFleetPlanner(
            town=self.town,
            message_bus=self.bus,
        )
        self.simulator: VehicleSimulator = VehicleSimulator(
            town=self.town,
            fuel_service=self.fuel_service,
            message_bus=self.bus,
            fleet_planner=self.fleet_planner,
        )
        self.diversion_agent: LandfillDiversionAgent = LandfillDiversionAgent(
            message_bus=self.bus,
        )
        self.citizen_workflow: CitizenReportWorkflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=GeminiService(),
            message_bus=self.bus,
        )

        self.last_sensor_cycle: dict[str, Any] | None = None
        self.last_plan: dict[str, Any] | None = None
        self.last_simulation: dict[str, Any] | None = None
        self.last_diversion_report: dict[str, Any] | None = None
        self.last_citizen_report: dict[str, Any] | None = None
        self.citizen_conversation: list[dict[str, Any]] = []
        self.awaiting_clarification: bool = False
        self._pending_citizen_report: dict[str, Any] | None = None
        self.last_status_message: str = "Simulation initialized."

        self.total_waste_collected_kg: float = 0.0
        self.total_fuel_consumed_liters: float = 0.0
        self.total_distance_travelled_km: float = 0.0
        self.baseline_distance_km: float = 0.0
        self.baseline_fuel_liters: float = 0.0
        self.collected_batches_buffer: list[dict[str, Any]] = []
        self._cumulative_organic_kg: float = 0.0
        self._sensor_cycle_count: int = 0

        return {
            "status": "reset",
            "message": self.last_status_message,
        }

    def generate_new_sensor_readings(self) -> dict[str, Any]:
        """Generate new sensor readings and run a BinSensorAgent cycle."""
        self._sensor_cycle_count += 1
        if self._sensor_cycle_count == 1:
            readings = create_sample_sensor_readings()
        else:
            readings = {}
            for bin_obj in self.town.get_all_bins():
                fill_ratio = self._rng.uniform(0.25, 1.0)
                readings[bin_obj.bin_id] = round(
                    bin_obj.waste_capacity_kg * fill_ratio, 1
                )

        cycle_result = self.sensor_agent.run_cycle(readings)
        self.fleet_planner.receive_requests()
        self.last_sensor_cycle = cycle_result
        self.last_status_message = (
            f"Sensor cycle #{self._sensor_cycle_count} completed: "
            f"{len(cycle_result['requests_sent'])} request(s) sent, "
            f"{len(cycle_result['abnormal_alerts'])} abnormal alert(s)."
        )
        return cycle_result

    def run_simulation(self) -> dict[str, Any]:
        """Plan routes via OR-Tools CVRP and run VehicleSimulator."""
        if (
            not self.fleet_planner.get_pending_requests()
            and self.last_sensor_cycle is None
        ):
            self.generate_new_sensor_readings()

        plan = self.fleet_planner.plan_routes(dispatch_proposals=True)
        self.last_plan = plan

        if not plan["vehicle_assignments"]:
            self.last_status_message = (
                "No vehicle routes planned (no pending requests or no available vehicles)."
            )
            return {
                "plan": plan,
                "simulation": None,
                "message": self.last_status_message,
            }

        bin_waste_types = {
            b.bin_id: b.waste_type.value for b in self.town.get_all_bins()
        }

        # Reset vehicle loads at depot before a fresh dispatch cycle if idle
        for vehicle in self.town.get_all_vehicles():
            if vehicle.vehicle_status == VehicleStatus.IDLE:
                vehicle.current_load_kg = 0.0

        sim_result = self.simulator.simulate_routes(
            plan_result=plan,
            reassign_unfinished=True,
        )
        self.last_simulation = sim_result

        run_waste = float(sim_result["total_waste_collected_kg"])
        run_fuel = float(sim_result["total_fuel_consumed_liters"])
        run_dist = float(sim_result["total_distance_travelled_km"])

        self.total_waste_collected_kg = round(
            self.total_waste_collected_kg + run_waste, 2
        )
        self.total_fuel_consumed_liters = round(
            self.total_fuel_consumed_liters + run_fuel, 4
        )
        self.total_distance_travelled_km = round(
            self.total_distance_travelled_km + run_dist, 2
        )

        # Accumulate collected waste batches for LandfillDiversionAgent
        for v_res in self._iter_vehicle_results(sim_result):
            for stop in v_res["completed_stops"]:
                collected_kg = float(stop.get("collected_kg", 0.0))
                if collected_kg > 0:
                    bin_id = stop["bin_id"]
                    self.collected_batches_buffer.append(
                        {
                            "category": bin_waste_types.get(bin_id, "other"),
                            "weight_kg": collected_kg,
                            "source_bin_id": bin_id,
                        }
                    )

        # Compute unoptimized baseline (individual depot round-trip per stop)
        self._accumulate_baseline_for_run(sim_result)

        self.last_status_message = (
            f"Simulation completed: collected {run_waste:.1f} kg across "
            f"{run_dist:.1f} km using {run_fuel:.2f} L fuel."
        )
        return {
            "plan": plan,
            "simulation": sim_result,
            "message": self.last_status_message,
        }

    def simulate_vehicle_breakdown(
        self, vehicle_id: str | None = None
    ) -> dict[str, Any]:
        """Mark a vehicle as broken down and replan pending routes."""
        target_id = vehicle_id
        if target_id is None:
            available = self.fleet_planner.get_available_vehicles()
            if available:
                target_id = available[0].vehicle_id
            else:
                vehicles = self.town.get_all_vehicles()
                if not vehicles:
                    self.last_status_message = "No vehicles exist in the town."
                    return {"vehicle_id": None, "plan": None, "message": self.last_status_message}
                target_id = vehicles[0].vehicle_id

        replan_result = self.fleet_planner.handle_vehicle_breakdown(
            target_id, dispatch_proposals=True
        )
        self.last_plan = replan_result
        self.last_status_message = (
            f"Vehicle {target_id} marked as MAINTENANCE (breakdown). "
            f"Replanned {len(replan_result['vehicle_assignments'])} route(s)."
        )
        return {
            "vehicle_id": target_id,
            "plan": replan_result,
            "message": self.last_status_message,
        }

    def process_waste(self) -> dict[str, Any]:
        """Process collected waste through LandfillDiversionAgent."""
        items = list(self.collected_batches_buffer)
        report = self.diversion_agent.process_collected_waste(
            waste_items=items if items else None,
            publish_report=True,
        )
        self.collected_batches_buffer.clear()
        self.last_diversion_report = report
        self._cumulative_organic_kg = round(
            self._cumulative_organic_kg
            + float(report.get("category_weights_kg", {}).get("organic", 0.0)),
            2,
        )
        self.last_status_message = (
            f"Processed {report['total_collected_kg']:.1f} kg waste "
            f"(Diversion rate: {report['diversion_rate_pct']:.1f}%)."
        )
        return report

    def clear_citizen_conversation(self) -> None:
        """Reset the multi-turn citizen reporting conversation state."""
        self.citizen_conversation = []
        self.awaiting_clarification = False
        self._pending_citizen_report = None
        self.last_citizen_report = None

    def submit_citizen_complaint(self, complaint_text: str) -> dict[str, Any]:
        """Run the LangGraph CitizenReportWorkflow for a citizen complaint."""
        cleaned = complaint_text.strip()
        if not cleaned:
            result = {
                "raw_message": complaint_text,
                "extracted_report": None,
                "extraction_source": None,
                "extraction_error": "Complaint text cannot be empty.",
                "validation_result": {"is_valid": False, "reason": "Empty complaint."},
                "is_valid": False,
                "clarification_message": "Please enter a complaint description.",
                "status": "clarification_required",
            }
            self.last_citizen_report = result
            return result

        prior_history = (
            [
                {"role": m["role"], "content": m["content"]}
                for m in self.citizen_conversation
            ]
            if self.awaiting_clarification
            else []
        )
        previous_report = (
            self._pending_citizen_report if self.awaiting_clarification else None
        )
        self.citizen_conversation.append({"role": "user", "content": cleaned})

        try:
            wf_result = dict(
                self.citizen_workflow.run(
                    cleaned,
                    previous_report=previous_report,
                    conversation_history=prior_history,
                )
            )
        except Exception as exc:
            wf_result = {
                "raw_message": complaint_text,
                "extracted_report": None,
                "extraction_source": None,
                "extraction_error": str(exc),
                "validation_result": {"is_valid": False, "reason": str(exc)},
                "is_valid": False,
                "clarification_message": (
                    "Unable to process the complaint right now. Please try again."
                ),
                "status": "error",
            }
            self.awaiting_clarification = False
            self._pending_citizen_report = None
            self.citizen_conversation.append(
                {
                    "role": "assistant",
                    "content": wf_result["clarification_message"],
                    "status": "error",
                }
            )
            self.last_citizen_report = wf_result
            self.last_status_message = f"Citizen report processing error: {exc}"
            return wf_result

        self.fleet_planner.receive_requests()
        self.last_citizen_report = wf_result

        status = wf_result.get("status", "unknown")
        if status == "needs_clarification":
            self.awaiting_clarification = True
            self._pending_citizen_report = wf_result.get("extracted_report")
            assistant_text = wf_result.get("clarification_message") or (
                "Could you please clarify?\n"
                "- Where did you notice the issue?\n"
                "- What exactly is happening?"
            )
        elif wf_result.get("is_valid"):
            self.awaiting_clarification = False
            self._pending_citizen_report = None
            assistant_text = (
                wf_result.get("confirmation_message")
                or "Report understood."
            )
        else:
            self.awaiting_clarification = False
            self._pending_citizen_report = None
            assistant_text = (
                wf_result.get("error_message")
                or wf_result.get("clarification_message")
                or f"Workflow status: {status}"
            )

        self.citizen_conversation.append(
            {
                "role": "assistant",
                "content": assistant_text,
                "status": status,
            }
        )
        self.last_status_message = (
            f"Citizen report processed with status: {status}."
        )
        return wf_result

    def get_main_metrics(self) -> dict[str, Any]:
        """Return KPIs for the Main Dashboard."""
        bins = self.town.get_all_bins()
        critical_bins = [
            b
            for b in bins
            if b.status == BinStatus.FULL or b.fill_percentage >= 90.0
        ]
        pending_requests = self.fleet_planner.get_pending_requests()
        available_vehicles = self.fleet_planner.get_available_vehicles()
        fuel_per_ton = self._compute_fuel_per_ton(
            self.total_fuel_consumed_liters, self.total_waste_collected_kg
        )

        return {
            "total_bins": len(bins),
            "critical_bins": len(critical_bins),
            "pending_collection_requests": len(pending_requests),
            "available_vehicles": len(available_vehicles),
            "total_vehicles": len(self.town.get_all_vehicles()),
            "total_waste_collected_kg": self.total_waste_collected_kg,
            "total_fuel_consumed_liters": self.total_fuel_consumed_liters,
            "fuel_consumed_per_ton": fuel_per_ton,
            "fuel_note": SIMULATED_FUEL_NOTE,
        }

    def get_bin_monitoring_data(self) -> list[dict[str, Any]]:
        """Return bin fill levels, locations, quantities, and collection status."""
        pending_ids = {
            req.bin_id for req in self.fleet_planner.get_pending_requests()
        }
        rows: list[dict[str, Any]] = []
        for b in self.town.get_all_bins():
            rows.append(
                {
                    "bin_id": b.bin_id,
                    "location": b.location,
                    "waste_type": b.waste_type.value,
                    "current_waste_kg": b.current_waste_kg,
                    "waste_capacity_kg": b.waste_capacity_kg,
                    "fill_percentage": b.fill_percentage,
                    "status": b.status.value,
                    "collection_requested": b.bin_id in pending_ids,
                }
            )
        return rows

    def get_fleet_management_data(self) -> dict[str, Any]:
        """Return vehicle availability, capacity, routes, distance, and fuel."""
        assignments_by_vid: dict[str, dict[str, Any]] = {}
        if self.last_plan:
            for item in self.last_plan.get("vehicle_assignments", []):
                assignments_by_vid[item["vehicle_id"]] = item

        sim_by_vid: dict[str, dict[str, Any]] = {}
        if self.last_simulation:
            for item in self.last_simulation.get("vehicle_results", []):
                sim_by_vid[item["vehicle_id"]] = item

        available_ids = {
            v.vehicle_id for v in self.fleet_planner.get_available_vehicles()
        }

        vehicles_data: list[dict[str, Any]] = []
        for v in self.town.get_all_vehicles():
            assignment = assignments_by_vid.get(v.vehicle_id)
            sim_res = sim_by_vid.get(v.vehicle_id)
            stops = (
                assignment.get("ordered_stops", []) if assignment else []
            )
            route_str = (
                " -> ".join(f"{s['bin_id']} ({s['location']})" for s in stops)
                if stops
                else "No active route"
            )
            route_dist = (
                sim_res["distance_travelled_km"]
                if sim_res
                else (assignment["total_distance_km"] if assignment else 0.0)
            )
            fuel_used = sim_res["fuel_consumed_liters"] if sim_res else 0.0

            vehicles_data.append(
                {
                    "vehicle_id": v.vehicle_id,
                    "available": v.vehicle_id in available_ids,
                    "status": v.vehicle_status.value,
                    "current_location": v.current_location,
                    "current_load_kg": v.current_load_kg,
                    "capacity_kg": v.capacity_kg,
                    "available_capacity_kg": v.available_capacity_kg,
                    "current_route": route_str,
                    "route_distance_km": route_dist,
                    "fuel_consumed_liters": fuel_used,
                }
            )

        return {
            "vehicles": vehicles_data,
            "total_planned_distance_km": (
                self.last_plan.get("total_route_distance_km", 0.0)
                if self.last_plan
                else 0.0
            ),
            "total_simulated_fuel_liters": (
                self.last_simulation.get("total_fuel_consumed_liters", 0.0)
                if self.last_simulation
                else 0.0
            ),
            "fuel_note": SIMULATED_FUEL_NOTE,
        }

    def get_landfill_diversion_data(self) -> dict[str, Any]:
        """Return organic, recycled, composted, landfill waste, and diversion %."""
        totals = self.diversion_agent.get_cumulative_totals()
        total_kg = totals["total_collected_kg"]
        recycled_kg = totals["recycled_kg"]
        composted_kg = totals["composted_kg"]
        landfill_kg = totals["landfill_kg"]
        diverted_kg = round(recycled_kg + composted_kg, 2)
        diversion_pct = (
            round((diverted_kg / total_kg) * 100.0, 2) if total_kg > 0 else 0.0
        )

        organic_kg = self._cumulative_organic_kg

        return {
            "organic_waste_kg": organic_kg if organic_kg > 0 else composted_kg,
            "recycled_waste_kg": recycled_kg,
            "composted_waste_kg": composted_kg,
            "landfill_waste_kg": landfill_kg,
            "total_processed_kg": total_kg,
            "diversion_percentage": diversion_pct,
            "pending_buffer_kg": round(
                sum(float(b["weight_kg"]) for b in self.collected_batches_buffer),
                2,
            ),
            "last_report": self.last_diversion_report,
        }

    def get_performance_data(self) -> dict[str, Any]:
        """Return fuel/ton, distance, waste collected, and baseline vs optimised."""
        opt_fuel_per_ton = self._compute_fuel_per_ton(
            self.total_fuel_consumed_liters, self.total_waste_collected_kg
        )
        base_fuel_per_ton = self._compute_fuel_per_ton(
            self.baseline_fuel_liters, self.total_waste_collected_kg
        )
        distance_saved_km = round(
            max(0.0, self.baseline_distance_km - self.total_distance_travelled_km),
            2,
        )
        fuel_saved_liters = round(
            max(0.0, self.baseline_fuel_liters - self.total_fuel_consumed_liters),
            4,
        )

        return {
            "optimised": {
                "distance_travelled_km": self.total_distance_travelled_km,
                "waste_collected_kg": self.total_waste_collected_kg,
                "fuel_consumed_liters": self.total_fuel_consumed_liters,
                "fuel_per_ton_liters": opt_fuel_per_ton,
            },
            "baseline": {
                "distance_travelled_km": round(self.baseline_distance_km, 2),
                "waste_collected_kg": self.total_waste_collected_kg,
                "fuel_consumed_liters": round(self.baseline_fuel_liters, 4),
                "fuel_per_ton_liters": base_fuel_per_ton,
            },
            "savings": {
                "distance_saved_km": distance_saved_km,
                "fuel_saved_liters": fuel_saved_liters,
            },
            "fuel_note": SIMULATED_FUEL_NOTE,
        }

    def _accumulate_baseline_for_run(self, sim_result: dict[str, Any]) -> None:
        """Compute an unoptimized depot-to-bin round-trip baseline for comparison."""
        depot = self.fleet_planner.depot_location
        matrix = self.fleet_planner.distance_matrix
        avg_rate = 0.40  # Average fleet rate L/km
        vehicles = self.town.get_all_vehicles()
        if vehicles:
            avg_rate = sum(v.fuel_consumption_rate for v in vehicles) / len(vehicles)

        run_base_dist = 0.0
        for v_res in self._iter_vehicle_results(sim_result):
            for stop in v_res.get("completed_stops", []):
                loc = stop["location"]
                run_base_dist += 2.0 * matrix.get_distance(depot, loc)

        run_base_fuel = self.fuel_service.estimate_fuel_consumed(
            distance_km=run_base_dist,
            fuel_rate_liters_per_km=avg_rate,
        )
        self.baseline_distance_km = round(
            self.baseline_distance_km + run_base_dist, 2
        )
        self.baseline_fuel_liters = round(
            self.baseline_fuel_liters + run_base_fuel, 4
        )

    @staticmethod
    def _iter_vehicle_results(sim_result: dict[str, Any]) -> list[dict[str, Any]]:
        """Collect vehicle_results across initial and any reassigned simulation."""
        results: list[dict[str, Any]] = []
        current: dict[str, Any] | None = sim_result
        while current is not None:
            results.extend(current.get("vehicle_results", []))
            current = current.get("reassigned_simulation")
        return results

    @staticmethod
    def _compute_fuel_per_ton(fuel_liters: float, waste_kg: float) -> float:
        """Convert kg to metric tons and compute liters per ton."""
        if waste_kg <= 0:
            return 0.0
        tons = waste_kg / 1000.0
        return round(fuel_liters / tons, 2)
