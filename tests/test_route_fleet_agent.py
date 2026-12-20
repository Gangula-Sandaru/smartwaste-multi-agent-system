"""Tests for Module 6: Dynamic Route Fleet Planner with OR-Tools CVRP."""

import unittest

from agents import (
    BinSensorAgent,
    CVRPRouteOptimizer,
    DynamicRouteFleetPlanner,
    PendingCollectionRequest,
    TownDistanceMatrix,
)
from agents.bin_sensor_agent import create_sample_sensor_readings
from communication import AgentMessage, MessageBus, MessageType
from environment.sample_data import create_sample_town
from models import VehicleStatus


class TestRouteFleetAgent(unittest.TestCase):
    """Verify OR-Tools CVRP optimization, constraints, and dynamic replanning."""

    def setUp(self) -> None:
        self.town = create_sample_town()
        self.bus = MessageBus()
        self.planner = DynamicRouteFleetPlanner(
            town=self.town,
            message_bus=self.bus,
        )

    def _publish_request(
        self,
        bin_id: str,
        location: str,
        weight_kg: float,
        priority: str = "HIGH",
        sender: str = "BinSensorAgent",
    ) -> None:
        self.bus.publish(
            AgentMessage(
                sender=sender,
                receiver="DynamicRouteFleetPlanner",
                message_type=MessageType.COLLECTION_REQUEST,
                data={
                    "bin_id": bin_id,
                    "location": location,
                    "waste_weight_kg": weight_kg,
                    "priority": priority,
                },
            )
        )

    def test_distance_matrix_and_pure_cvrp_optimizer_decoupled(self) -> None:
        """CVRPRouteOptimizer optimizes multi-stop routes without MessageBus."""
        matrix = TownDistanceMatrix(self.town.get_locations())
        self.assertEqual(matrix.get_distance("Town Market", "Town Market"), 0.0)
        self.assertEqual(
            matrix.get_distance("Town Market", "Hospital"),
            matrix.get_distance("Hospital", "Town Market"),
        )

        optimizer = CVRPRouteOptimizer(distance_matrix=matrix)
        requests = [
            PendingCollectionRequest(
                request_id="req-1",
                bin_id="BIN-001",
                location="Town Market",
                waste_weight_kg=90.0,
                priority="HIGH",
            ),
            PendingCollectionRequest(
                request_id="req-2",
                bin_id="BIN-002",
                location="Hospital",
                waste_weight_kg=60.0,
                priority="HIGH",
            ),
        ]
        veh1 = self.town.get_vehicle("VEH-001")
        result = optimizer.optimize(requests=requests, vehicles=[veh1])

        self.assertEqual(len(result["vehicle_assignments"]), 1)
        assignment = result["vehicle_assignments"][0]
        self.assertEqual(assignment["vehicle_id"], "VEH-001")
        self.assertEqual(len(assignment["ordered_stops"]), 2)
        self.assertEqual(assignment["estimated_load_kg"], 150.0)
        self.assertGreater(result["total_route_distance_km"], 0.0)
        self.assertEqual(result["unassigned_requests"], [])

    def test_capacity_violation_leaves_excess_requests_pending(self) -> None:
        """Requests exceeding available capacity remain pending with reasons."""
        # Limit VEH-001 to 100 kg available and make VEH-002 unavailable
        veh1 = self.town.get_vehicle("VEH-001")
        veh1.current_load_kg = 400.0  # 100 kg available
        veh2 = self.town.get_vehicle("VEH-002")
        veh2.vehicle_status = VehicleStatus.MAINTENANCE

        self._publish_request("BIN-001", "Town Market", 90.0, priority="CRITICAL")
        self._publish_request("BIN-002", "Hospital", 60.0, priority="LOW")

        result = self.planner.plan_routes()

        self.assertEqual(len(result["vehicle_assignments"]), 1)
        assigned = result["vehicle_assignments"][0]
        self.assertLessEqual(
            assigned["estimated_load_kg"], assigned["available_capacity_kg"]
        )
        self.assertEqual(assigned["ordered_stops"][0]["bin_id"], "BIN-001")

        self.assertEqual(len(result["unassigned_requests"]), 1)
        self.assertEqual(result["unassigned_requests"][0]["bin_id"], "BIN-002")
        self.assertIn("capacity", result["unassigned_requests"][0]["reason"].lower())
        # Both requests remain tracked in pending_requests until completed
        self.assertEqual(len(self.planner.get_pending_requests()), 2)

    def test_unavailable_vehicles_never_receive_assignments(self) -> None:
        """If all vehicles are unavailable, requests stay pending unassigned."""
        for v in self.town.get_all_vehicles():
            v.vehicle_status = VehicleStatus.EN_ROUTE

        self._publish_request("BIN-001", "Town Market", 90.0, priority="HIGH")
        result = self.planner.plan_routes()

        self.assertEqual(result["vehicle_assignments"], [])
        self.assertEqual(len(result["unassigned_requests"]), 1)
        self.assertIn("No available vehicles", result["unassigned_requests"][0]["reason"])
        self.assertEqual(result["proposals_sent"], [])
        self.assertEqual(len(self.planner.get_pending_requests()), 1)

    def test_invalid_bin_request_not_assigned_and_not_discarded(self) -> None:
        """Collection request without a valid bin stays pending with a reason."""
        self._publish_request("BIN-999", "Town Market", 50.0, priority="HIGH")
        result = self.planner.plan_routes()

        self.assertEqual(result["vehicle_assignments"], [])
        self.assertEqual(len(result["unassigned_requests"]), 1)
        self.assertIn("Unknown bin_id", result["unassigned_requests"][0]["reason"])
        self.assertEqual(len(self.planner.get_pending_requests()), 1)

    def test_multiple_vehicles_split_load_when_required(self) -> None:
        """Multiple vehicles are used when one vehicle cannot carry all stops."""
        # Set VEH-001 available=100 kg, VEH-002 available=100 kg
        self.town.get_vehicle("VEH-001").current_load_kg = 400.0
        self.town.get_vehicle("VEH-002").current_load_kg = 700.0

        self._publish_request("BIN-001", "Town Market", 90.0, priority="HIGH")
        self._publish_request("BIN-005", "Bus Station", 85.0, priority="HIGH")

        result = self.planner.plan_routes()

        self.assertEqual(len(result["vehicle_assignments"]), 2)
        self.assertEqual(result["unassigned_requests"], [])
        self.assertEqual(result["total_estimated_load_kg"], 175.0)
        for assignment in result["vehicle_assignments"]:
            self.assertLessEqual(
                assignment["estimated_load_kg"],
                assignment["available_capacity_kg"],
            )

        # Verify PROPOSE messages were dispatched to both vehicles
        self.assertEqual(len(self.bus.receive("VEH-001", MessageType.PROPOSE)), 1)
        self.assertEqual(len(self.bus.receive("VEH-002", MessageType.PROPOSE)), 1)

    def test_dynamic_urgent_request_unavailable_and_breakdown_replanning(self) -> None:
        """Simulate urgent request, unavailable vehicle, and breakdown replanning."""
        self._publish_request("BIN-001", "Town Market", 90.0, priority="MEDIUM")
        initial = self.planner.plan_routes()
        self.assertEqual(len(initial["vehicle_assignments"]), 1)
        assigned_veh_id = initial["vehicle_assignments"][0]["vehicle_id"]

        # 1. Urgent request arrives -> replans to include BIN-002
        after_urgent = self.planner.handle_urgent_request(
            {
                "bin_id": "BIN-002",
                "location": "Hospital",
                "waste_weight_kg": 60.0,
                "priority": "CRITICAL",
            }
        )
        all_stops = [
            stop["bin_id"]
            for a in after_urgent["vehicle_assignments"]
            for stop in a["ordered_stops"]
        ]
        self.assertIn("BIN-001", all_stops)
        self.assertIn("BIN-002", all_stops)

        # 2. Assigned vehicle breaks down -> status becomes MAINTENANCE and other vehicle takes over
        other_veh_id = "VEH-002" if assigned_veh_id == "VEH-001" else "VEH-001"
        # Ensure we know which vehicle currently holds stops and break it down
        active_veh_id = after_urgent["vehicle_assignments"][0]["vehicle_id"]
        backup_veh_id = "VEH-002" if active_veh_id == "VEH-001" else "VEH-001"

        after_breakdown = self.planner.handle_vehicle_breakdown(active_veh_id)
        self.assertEqual(
            self.town.get_vehicle(active_veh_id).vehicle_status,
            VehicleStatus.MAINTENANCE,
        )
        self.assertEqual(len(after_breakdown["vehicle_assignments"]), 1)
        self.assertEqual(
            after_breakdown["vehicle_assignments"][0]["vehicle_id"],
            backup_veh_id,
        )
        reassigned_stops = [
            s["bin_id"]
            for s in after_breakdown["vehicle_assignments"][0]["ordered_stops"]
        ]
        self.assertCountEqual(reassigned_stops, ["BIN-001", "BIN-002"])

        # 3. Backup vehicle also becomes unavailable -> requests stay pending unassigned
        after_all_down = self.planner.handle_vehicle_unavailable(backup_veh_id)
        self.assertEqual(after_all_down["vehicle_assignments"], [])
        self.assertEqual(len(after_all_down["unassigned_requests"]), 2)
        self.assertEqual(len(self.planner.get_pending_requests()), 2)

    def test_end_to_end_bin_sensor_to_fleet_planner(self) -> None:
        """BinSensorAgent telemetry requests are planned by DynamicRouteFleetPlanner."""
        sensor_agent = BinSensorAgent(town=self.town, message_bus=self.bus)
        sensor_agent.run_cycle(create_sample_sensor_readings())

        plan = self.planner.plan_routes()
        # Sample readings trigger BIN-001 (95kg), BIN-002 (64kg), BIN-003 (66kg)
        assigned_bins = {
            stop["bin_id"]
            for a in plan["vehicle_assignments"]
            for stop in a["ordered_stops"]
        }
        self.assertEqual(assigned_bins, {"BIN-001", "BIN-002", "BIN-003"})
        self.assertEqual(plan["unassigned_requests"], [])
        self.assertGreater(plan["total_route_distance_km"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
