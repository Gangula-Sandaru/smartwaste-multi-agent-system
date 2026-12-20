"""Tests for Module 7: Vehicle and Fuel Simulation."""

import unittest

from agents import BinSensorAgent, DynamicRouteFleetPlanner
from agents.bin_sensor_agent import create_sample_sensor_readings
from communication import MessageBus
from environment.sample_data import create_sample_town
from models import BinStatus, VehicleStatus
from services import FuelService, SIMULATED_FUEL_NOTE
from simulation import FailureEvent, VehicleSimulator


class TestVehicleAndFuelSimulation(unittest.TestCase):
    """Verify FuelService and VehicleSimulator normal and failure scenarios."""

    def setUp(self) -> None:
        self.town = create_sample_town()
        self.bus = MessageBus()
        self.fuel_service = FuelService()
        self.planner = DynamicRouteFleetPlanner(
            town=self.town,
            message_bus=self.bus,
        )
        self.simulator = VehicleSimulator(
            town=self.town,
            fuel_service=self.fuel_service,
            message_bus=self.bus,
            fleet_planner=self.planner,
        )

    def test_fuel_service_basic_and_load_dependent_models(self) -> None:
        """Verify linear fuel model, per-vehicle rates, and simulated note."""
        veh1 = self.town.get_vehicle("VEH-001")  # 0.35 L/km
        veh2 = self.town.get_vehicle("VEH-002")  # 0.45 L/km

        est1 = self.fuel_service.estimate_for_vehicle(veh1, distance_km=10.0)
        est2 = self.fuel_service.estimate_for_vehicle(veh2, distance_km=10.0)

        self.assertEqual(est1["fuel_consumed_liters"], 3.5)
        self.assertEqual(est2["fuel_consumed_liters"], 4.5)
        self.assertTrue(est1["is_simulated_estimate"])
        self.assertEqual(est1["note"], SIMULATED_FUEL_NOTE)

        # Optional load-dependent factor
        loaded_fuel = self.fuel_service.estimate_fuel_consumed(
            distance_km=10.0,
            fuel_rate_liters_per_km=0.35,
            current_load_kg=200.0,
            load_factor_per_kg=0.001,  # +20% at 200 kg
        )
        self.assertAlmostEqual(loaded_fuel, 4.2, places=4)

        with self.assertRaises(ValueError):
            self.fuel_service.estimate_fuel_consumed(-1.0, 0.35)

    def test_complete_simulated_collection_route_and_print_summary(self) -> None:
        """Run full sensor -> planner -> simulator route and verify outputs."""
        sensor_agent = BinSensorAgent(town=self.town, message_bus=self.bus)
        sensor_agent.run_cycle(create_sample_sensor_readings())

        plan = self.planner.plan_routes()
        sim_result = self.simulator.simulate_routes(plan_result=plan)

        print("\n=== Module 7: Simulated Collection Route Summary ===")
        print(f"Total Distance Travelled: {sim_result['total_distance_travelled_km']} km")
        print(f"Total Waste Collected:    {sim_result['total_waste_collected_kg']} kg")
        print(
            f"Total Fuel Consumed:      {sim_result['total_fuel_consumed_liters']} L "
            f"({sim_result['fuel_note']})"
        )
        for v_res in sim_result["vehicle_results"]:
            print(
                f"  Vehicle {v_res['vehicle_id']} | Status: {v_res['status']} | "
                f"Distance: {v_res['distance_travelled_km']} km | "
                f"Collected: {v_res['waste_collected_kg']} kg | "
                f"Fuel: {v_res['fuel_consumed_liters']} L | "
                f"Remaining Cap: {v_res['remaining_capacity_kg']} kg"
            )
        for b_info in sim_result["updated_bins"]:
            print(
                f"  Bin {b_info['bin_id']} ({b_info['location']}): "
                f"{b_info['current_waste_kg']}/{b_info['waste_capacity_kg']} kg "
                f"({b_info['fill_percentage']}%) [{b_info['status']}]"
            )

        self.assertGreater(sim_result["total_distance_travelled_km"], 0.0)
        self.assertAlmostEqual(sim_result["total_waste_collected_kg"], 225.0, places=2)
        self.assertGreater(sim_result["total_fuel_consumed_liters"], 0.0)
        self.assertEqual(sim_result["unfinished_jobs"], [])

        # Collected bins (BIN-001, BIN-002, BIN-003) should now be empty & NORMAL
        for bin_id in ("BIN-001", "BIN-002", "BIN-003"):
            bin_obj = self.town.get_bin(bin_id)
            self.assertEqual(bin_obj.current_waste_kg, 0.0)
            self.assertEqual(bin_obj.status, BinStatus.NORMAL)

        # Vehicles return to Waste Depot and become IDLE
        for v_res in sim_result["vehicle_results"]:
            self.assertEqual(v_res["final_location"], "Waste Depot")
            self.assertEqual(v_res["status"], VehicleStatus.IDLE.value)

    def test_vehicle_breakdown_and_reassignment_of_unfinished_jobs(self) -> None:
        """Breakdown mid-route sets MAINTENANCE and reassigns unfinished stops."""
        # Force all stops onto VEH-001 initially by making VEH-002 busy
        self.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.EN_ROUTE

        sensor_agent = BinSensorAgent(town=self.town, message_bus=self.bus)
        sensor_agent.run_cycle(create_sample_sensor_readings())
        plan = self.planner.plan_routes()
        self.assertEqual(len(plan["vehicle_assignments"]), 1)
        self.assertEqual(plan["vehicle_assignments"][0]["vehicle_id"], "VEH-001")

        # Now make VEH-002 idle so it can take over when VEH-001 breaks down
        self.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.IDLE

        sim_result = self.simulator.simulate_routes(
            plan_result=plan,
            failure_events=[
                FailureEvent(
                    vehicle_id="VEH-001",
                    failure_type="breakdown",
                    after_stop_index=1,
                    reason="Engine overheating after first stop.",
                )
            ],
            reassign_unfinished=True,
        )

        veh1_res = sim_result["vehicle_results"][0]
        self.assertEqual(veh1_res["status"], VehicleStatus.MAINTENANCE.value)
        self.assertEqual(len(veh1_res["completed_stops"]), 1)
        self.assertEqual(len(veh1_res["unfinished_stops"]), 2)
        self.assertIsNotNone(sim_result["reassigned_simulation"])

        reassigned_res = sim_result["reassigned_simulation"]["vehicle_results"][0]
        self.assertEqual(reassigned_res["vehicle_id"], "VEH-002")
        self.assertEqual(len(reassigned_res["completed_stops"]), 2)
        self.assertAlmostEqual(sim_result["total_waste_collected_kg"], 225.0, places=2)

    def test_route_interruption_preserves_unfinished_jobs(self) -> None:
        """Route interruption stops execution and returns unfinished jobs."""
        sensor_agent = BinSensorAgent(town=self.town, message_bus=self.bus)
        sensor_agent.run_cycle(create_sample_sensor_readings())
        plan = self.planner.plan_routes()
        target_veh = plan["vehicle_assignments"][0]["vehicle_id"]

        sim_result = self.simulator.simulate_routes(
            plan_result=plan,
            failure_events=[
                FailureEvent(
                    vehicle_id=target_veh,
                    failure_type="route_interruption",
                    after_stop_index=0,
                    reason="Road blocked due to parade.",
                )
            ],
            reassign_unfinished=False,
        )

        self.assertEqual(len(sim_result["unfinished_jobs"]), 3)
        self.assertEqual(
            sim_result["vehicle_results"][0]["failure_type"],
            "route_interruption",
        )

    def test_fuel_exhaustion_stops_vehicle_and_reassigns(self) -> None:
        """Low fuel triggers fuel_exhaustion and reassigns remaining stops."""
        # Force initial assignment onto VEH-001
        self.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.EN_ROUTE
        sensor_agent = BinSensorAgent(town=self.town, message_bus=self.bus)
        sensor_agent.run_cycle(create_sample_sensor_readings())
        plan = self.planner.plan_routes()

        # Make VEH-002 available with plenty of fuel for reassignment
        self.town.get_vehicle("VEH-002").vehicle_status = VehicleStatus.IDLE

        # Give VEH-001 only 0.5 L of fuel (enough for ~1.43 km, not full route)
        sim_result = self.simulator.simulate_routes(
            plan_result=plan,
            vehicle_fuel_liters={"VEH-001": 0.5, "VEH-002": 50.0},
            reassign_unfinished=True,
        )

        veh1_res = sim_result["vehicle_results"][0]
        self.assertEqual(veh1_res["failure_type"], "fuel_exhaustion")
        self.assertEqual(veh1_res["remaining_fuel_liters"], 0.0)
        self.assertEqual(veh1_res["status"], VehicleStatus.MAINTENANCE.value)
        self.assertEqual(len(veh1_res["unfinished_stops"]), 3)

        self.assertIsNotNone(sim_result["reassigned_simulation"])
        self.assertAlmostEqual(sim_result["total_waste_collected_kg"], 225.0, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
