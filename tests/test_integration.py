"""End-to-end integration tests across all SmartWaste modules."""

from __future__ import annotations

import io
from contextlib import redirect_stdout
import unittest

import main as cli_main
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
from models import VehicleStatus
from services import FuelService, GeminiConfig, GeminiService
from simulation import FailureEvent, VehicleSimulator


class TestEndToEndIntegration(unittest.TestCase):
    """Verify full 14-step integration, mass balance, and failure resilience."""

    def test_full_fourteen_step_integration_sequence(self) -> None:
        """Execute steps 1-14 end-to-end and verify data consistency."""
        # 1. Load town environment & 2. Initialise MessageBus
        town = create_sample_town()
        bus = MessageBus()

        # 3 & 4. Initialise BinSensorAgent and run simulated sensor readings
        sensor_agent = BinSensorAgent(town=town, message_bus=bus)
        sensor_result = sensor_agent.run_cycle(create_sample_sensor_readings())
        self.assertEqual(len(sensor_result["requests_sent"]), 3)
        self.assertEqual(len(sensor_result["abnormal_alerts"]), 1)

        # 5 & 6. Process citizen reports through Gemini (simulation mode) & validation
        gemini = GeminiService(simulation_mode=True)
        workflow = CitizenReportWorkflow(
            town=town,
            gemini_service=gemini,
            message_bus=bus,
        )
        valid_wf = workflow.run(
            "The bin at the Bus Station is overflowing, please collect urgently!"
        )
        self.assertTrue(valid_wf["is_valid"])
        self.assertEqual(valid_wf["status"], "collection_requested")

        ambiguous_wf = workflow.run("Something looks weird over there.")
        self.assertFalse(ambiguous_wf["is_valid"])
        self.assertEqual(ambiguous_wf["status"], "needs_clarification")

        # 7 & 8. DynamicRouteFleetPlanner + OR-Tools CVRP
        planner = DynamicRouteFleetPlanner(town=town, message_bus=bus)
        plan = planner.plan_routes(dispatch_proposals=True)
        self.assertGreater(len(plan["vehicle_assignments"]), 0)
        self.assertEqual(plan["unassigned_requests"], [])

        # Verify no vehicle capacity violation in plan
        for assignment in plan["vehicle_assignments"]:
            self.assertLessEqual(
                assignment["estimated_load_kg"],
                assignment["available_capacity_kg"],
            )

        # 9. Simulate vehicle travel, collection, and fuel consumption
        simulator = VehicleSimulator(
            town=town,
            fuel_service=FuelService(),
            message_bus=bus,
            fleet_planner=planner,
        )
        sim_result = simulator.simulate_routes(plan_result=plan)
        self.assertGreater(sim_result["total_distance_travelled_km"], 0.0)
        self.assertGreater(sim_result["total_fuel_consumed_liters"], 0.0)
        self.assertAlmostEqual(
            sim_result["total_waste_collected_kg"], 310.0, places=2
        )

        # 10 & 11. Pass collected waste to LandfillDiversionAgent
        bin_types = {b.bin_id: b.waste_type.value for b in town.get_all_bins()}
        batches = [
            {
                "category": bin_types[stop["bin_id"]],
                "weight_kg": stop["collected_kg"],
                "source_bin_id": stop["bin_id"],
            }
            for v_res in sim_result["vehicle_results"]
            for stop in v_res["completed_stops"]
        ]
        diversion_agent = LandfillDiversionAgent(message_bus=bus)
        diversion_report = diversion_agent.process_collected_waste(batches)

        # Mass balance between collection simulation and landfill diversion
        self.assertAlmostEqual(
            diversion_report["total_collected_kg"],
            sim_result["total_waste_collected_kg"],
            places=2,
        )
        self.assertAlmostEqual(
            diversion_report["recycled_kg"]
            + diversion_report["composted_kg"]
            + diversion_report["landfill_kg"],
            diversion_report["total_collected_kg"],
            places=2,
        )

    def test_bin_sensor_receives_completed_messages_across_cycles(self) -> None:
        """BinSensorAgent clears active requests after VehicleSimulator empties bins."""
        town = create_sample_town()
        bus = MessageBus()
        sensor = BinSensorAgent(town=town, message_bus=bus)
        planner = DynamicRouteFleetPlanner(town=town, message_bus=bus)
        simulator = VehicleSimulator(
            town=town,
            fuel_service=FuelService(),
            message_bus=bus,
            fleet_planner=planner,
        )

        readings = {
            "BIN-001": 95.0,
            "BIN-002": 10.0,
            "BIN-003": 10.0,
            "BIN-004": 10.0,
            "BIN-005": 10.0,
        }
        cycle1 = sensor.run_cycle(readings)
        self.assertEqual(len(cycle1["requests_sent"]), 1)

        plan = planner.plan_routes()
        simulator.simulate_routes(plan_result=plan)

        # Second cycle with BIN-001 full again should NOT be skipped as duplicate
        cycle2 = sensor.run_cycle(readings)
        self.assertEqual(len(cycle2["requests_sent"]), 1)
        self.assertEqual(cycle2["skipped_duplicates"], [])

    def test_dashboard_tracks_reassigned_simulation_and_all_vehicles_down(self) -> None:
        """Dashboard handles reassigned routes and zero-available-vehicle state."""
        service = SmartWasteDashboardService(seed=7)
        service.generate_new_sensor_readings()

        # Force all initial work onto VEH-001, then simulate breakdown mid-route
        service.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.EN_ROUTE
        plan = service.fleet_planner.plan_routes()
        service.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.IDLE

        sim_result = service.simulator.simulate_routes(
            plan_result=plan,
            failure_events=[
                FailureEvent(
                    vehicle_id="VEH-001",
                    failure_type="breakdown",
                    after_stop_index=1,
                )
            ],
            reassign_unfinished=True,
        )
        self.assertIsNotNone(sim_result["reassigned_simulation"])

        # Verify _iter_vehicle_results gathers both initial and reassigned stops
        all_v_res = service._iter_vehicle_results(sim_result)
        total_from_stops = sum(
            stop["collected_kg"]
            for v in all_v_res
            for stop in v["completed_stops"]
        )
        self.assertAlmostEqual(
            total_from_stops,
            sim_result["total_waste_collected_kg"],
            places=2,
        )

        # Break down remaining vehicle and verify run_simulation does not crash
        service.simulate_vehicle_breakdown("VEH-002")
        service.generate_new_sensor_readings()
        out = service.run_simulation()
        self.assertIsNone(out["simulation"])
        self.assertIn("No vehicle routes planned", out["message"])

    def test_gemini_api_failure_handled_gracefully_by_dashboard(self) -> None:
        """Citizen complaint errors never crash the dashboard service."""
        service = SmartWasteDashboardService(seed=1)

        class BrokenClient:
            class models:
                @staticmethod
                def generate_content(**kwargs):  # type: ignore[no-untyped-def]
                    raise RuntimeError("Simulated outage")

        # Even with fallback disabled, workflow routes to error_handler safely
        broken_gemini = GeminiService(
            config=GeminiConfig(fallback_to_simulation=False),
            client=BrokenClient(),
        )
        service.citizen_workflow = CitizenReportWorkflow(
            town=service.town,
            gemini_service=broken_gemini,
            message_bus=service.bus,
        )
        result = service.submit_citizen_complaint(
            "The bin at the Hospital is overflowing!"
        )
        self.assertFalse(result["is_valid"])
        self.assertEqual(result["status"], "api_error")

    def test_cli_main_runs_end_to_end(self) -> None:
        """Running main.main() completes without raising exceptions."""
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli_main.main()
        output = buf.getvalue()
        self.assertIn("1. Town Environment", output)
        self.assertIn("8. Landfill Diversion Agent", output)
        self.assertIn("10. SmartWaste Dashboard Service", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
