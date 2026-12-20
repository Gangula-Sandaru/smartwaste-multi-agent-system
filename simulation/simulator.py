"""Module 7: Vehicle movement, waste collection, fuel, and failure simulation."""

from dataclasses import dataclass
from typing import Any

from agents.route_fleet_agent import DynamicRouteFleetPlanner, TownDistanceMatrix
from communication import AgentMessage, MessageBus, MessageType
from environment import Town
from models import BinStatus, Vehicle, VehicleStatus
from services.fuel_service import FuelService, SIMULATED_FUEL_NOTE


@dataclass
class FailureEvent:
    """Configured failure or interruption to inject during route simulation."""

    vehicle_id: str
    failure_type: str  # "breakdown", "route_interruption", or "fuel_exhaustion"
    after_stop_index: int = 0
    reason: str | None = None


class VehicleSimulator:
    """Simulates vehicle travel, waste collection, fuel usage, and failures."""

    def __init__(
        self,
        town: Town,
        fuel_service: FuelService | None = None,
        distance_matrix: TownDistanceMatrix | None = None,
        message_bus: MessageBus | None = None,
        fleet_planner: DynamicRouteFleetPlanner | None = None,
    ) -> None:
        """Initialize simulator with Town, FuelService, and optional planner/bus."""
        if not isinstance(town, Town):
            raise TypeError("town must be a Town instance.")

        self.town = town
        self.fuel_service = fuel_service or FuelService()
        self.distance_matrix = distance_matrix or TownDistanceMatrix(
            town.get_locations()
        )
        self.message_bus = message_bus
        self.fleet_planner = fleet_planner

    def simulate_routes(
        self,
        plan_result: dict[str, Any] | None = None,
        assignments: list[dict[str, Any]] | None = None,
        vehicle_fuel_liters: dict[str, float] | None = None,
        failure_events: list[FailureEvent] | None = None,
        reassign_unfinished: bool = False,
        _replan_round: int = 0,
    ) -> dict[str, Any]:
        """Simulate planned vehicle routes, collection, fuel, and failures."""
        route_list = self._resolve_assignments(plan_result, assignments)
        fuel_tanks = dict(vehicle_fuel_liters or {})
        events_by_vehicle: dict[str, list[FailureEvent]] = {}
        for event in failure_events or []:
            events_by_vehicle.setdefault(event.vehicle_id, []).append(event)

        vehicle_results: list[dict[str, Any]] = []
        all_unfinished: list[dict[str, Any]] = []
        total_distance_km = 0.0
        total_waste_kg = 0.0
        total_fuel_liters = 0.0

        for assignment in route_list:
            v_result = self._simulate_single_vehicle(
                assignment=assignment,
                fuel_tanks=fuel_tanks,
                vehicle_events=events_by_vehicle.get(
                    assignment["vehicle_id"], []
                ),
            )
            vehicle_results.append(v_result)
            total_distance_km += v_result["distance_travelled_km"]
            total_waste_kg += v_result["waste_collected_kg"]
            total_fuel_liters += v_result["fuel_consumed_liters"]
            all_unfinished.extend(v_result["unfinished_stops"])

        reassigned_sim: dict[str, Any] | None = None
        if (
            reassign_unfinished
            and all_unfinished
            and self.fleet_planner is not None
            and _replan_round < 2
        ):
            for v_res in vehicle_results:
                if v_res["failure_reason"] is not None:
                    vid = v_res["vehicle_id"]
                    if v_res["failure_type"] in ("breakdown", "fuel_exhaustion"):
                        self.fleet_planner.handle_vehicle_breakdown(
                            vid, dispatch_proposals=False
                        )
                    else:
                        self.fleet_planner.handle_vehicle_unavailable(
                            vid, dispatch_proposals=False
                        )

            replan_output = self.fleet_planner.replan(dispatch_proposals=True)
            if replan_output["vehicle_assignments"]:
                reassigned_sim = self.simulate_routes(
                    plan_result=replan_output,
                    vehicle_fuel_liters=fuel_tanks,
                    failure_events=None,
                    reassign_unfinished=False,
                    _replan_round=_replan_round + 1,
                )
                total_distance_km += reassigned_sim["total_distance_travelled_km"]
                total_waste_kg += reassigned_sim["total_waste_collected_kg"]
                total_fuel_liters += reassigned_sim["total_fuel_consumed_liters"]

        updated_bins = [
            {
                "bin_id": b.bin_id,
                "location": b.location,
                "current_waste_kg": b.current_waste_kg,
                "waste_capacity_kg": b.waste_capacity_kg,
                "fill_percentage": b.fill_percentage,
                "status": b.status.value,
            }
            for b in self.town.get_all_bins()
        ]

        return {
            "vehicle_results": vehicle_results,
            "total_distance_travelled_km": round(total_distance_km, 2),
            "total_waste_collected_kg": round(total_waste_kg, 2),
            "total_fuel_consumed_liters": round(total_fuel_liters, 4),
            "is_simulated_fuel_estimate": True,
            "fuel_note": SIMULATED_FUEL_NOTE,
            "updated_bins": updated_bins,
            "unfinished_jobs": all_unfinished,
            "reassigned_simulation": reassigned_sim,
        }

    def _resolve_assignments(
        self,
        plan_result: dict[str, Any] | None,
        assignments: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """Extract vehicle assignments from plan_result, list, or MessageBus."""
        if assignments is not None:
            return list(assignments)
        if plan_result is not None:
            return list(plan_result.get("vehicle_assignments", []))
        if self.message_bus is not None:
            collected: list[dict[str, Any]] = []
            for vehicle in self.town.get_all_vehicles():
                msgs = self.message_bus.receive(
                    vehicle.vehicle_id, message_type=MessageType.PROPOSE
                )
                for msg in msgs:
                    collected.append(msg.data)
            return collected
        return []

    def _simulate_single_vehicle(
        self,
        assignment: dict[str, Any],
        fuel_tanks: dict[str, float],
        vehicle_events: list[FailureEvent],
    ) -> dict[str, Any]:
        """Simulate one vehicle's route stop-by-stop."""
        vehicle_id = assignment["vehicle_id"]
        vehicle = self.town.get_vehicle(vehicle_id)
        stops = list(assignment.get("ordered_stops", []))
        end_location = assignment.get("end_location", vehicle.current_location)

        distance_km = 0.0
        waste_collected_kg = 0.0
        fuel_consumed = 0.0
        completed_stops: list[dict[str, Any]] = []
        unfinished_stops: list[dict[str, Any]] = []
        failure_type: str | None = None
        failure_reason: str | None = None

        event_by_stop = {e.after_stop_index: e for e in vehicle_events}

        for idx, stop in enumerate(stops):
            # Check injected failure before traveling to stop `idx`
            if idx in event_by_stop:
                ev = event_by_stop[idx]
                failure_type = ev.failure_type
                failure_reason = ev.reason or f"Simulated {ev.failure_type} at stop {idx}."
                self._apply_failure_status(vehicle, ev.failure_type)
                unfinished_stops = self._build_unfinished(stops[idx:], failure_reason)
                break

            target_loc = stop["location"]
            leg_dist = self.distance_matrix.get_distance(
                vehicle.current_location, target_loc
            )
            vehicle.vehicle_status = VehicleStatus.EN_ROUTE

            # Travel leg with fuel check
            leg_ok, traveled_dist, used_fuel = self._travel_leg(
                vehicle=vehicle,
                leg_distance_km=leg_dist,
                fuel_tanks=fuel_tanks,
            )
            distance_km += traveled_dist
            fuel_consumed += used_fuel

            if not leg_ok:
                failure_type = "fuel_exhaustion"
                failure_reason = (
                    f"Fuel exhausted en route to '{target_loc}' "
                    f"(covered {traveled_dist}/{leg_dist} km)."
                )
                vehicle.vehicle_status = VehicleStatus.MAINTENANCE
                unfinished_stops = self._build_unfinished(stops[idx:], failure_reason)
                break

            vehicle.current_location = target_loc
            vehicle.vehicle_status = VehicleStatus.COLLECTING

            collected = self._collect_at_stop(vehicle, stop)
            waste_collected_kg += collected
            completed_stops.append(
                {
                    "bin_id": stop["bin_id"],
                    "location": target_loc,
                    "collected_kg": collected,
                }
            )

        # Return to depot / end_location if no failure occurred
        if failure_reason is None and stops:
            return_dist = self.distance_matrix.get_distance(
                vehicle.current_location, end_location
            )
            vehicle.vehicle_status = VehicleStatus.RETURNING
            leg_ok, traveled_dist, used_fuel = self._travel_leg(
                vehicle=vehicle,
                leg_distance_km=return_dist,
                fuel_tanks=fuel_tanks,
            )
            distance_km += traveled_dist
            fuel_consumed += used_fuel

            if not leg_ok:
                failure_type = "fuel_exhaustion"
                failure_reason = (
                    f"Fuel exhausted while returning to '{end_location}'."
                )
                vehicle.vehicle_status = VehicleStatus.MAINTENANCE
            else:
                vehicle.current_location = end_location
                vehicle.vehicle_status = VehicleStatus.IDLE

        return {
            "vehicle_id": vehicle.vehicle_id,
            "status": vehicle.vehicle_status.value,
            "final_location": vehicle.current_location,
            "distance_travelled_km": round(distance_km, 2),
            "waste_collected_kg": round(waste_collected_kg, 2),
            "fuel_consumed_liters": round(fuel_consumed, 4),
            "remaining_fuel_liters": (
                round(fuel_tanks[vehicle_id], 4)
                if vehicle_id in fuel_tanks
                else None
            ),
            "vehicle_load_kg": round(vehicle.current_load_kg, 2),
            "remaining_capacity_kg": vehicle.available_capacity_kg,
            "completed_stops": completed_stops,
            "unfinished_stops": unfinished_stops,
            "failure_type": failure_type,
            "failure_reason": failure_reason,
            "is_simulated_fuel_estimate": True,
            "fuel_note": SIMULATED_FUEL_NOTE,
        }

    def _travel_leg(
        self,
        vehicle: Vehicle,
        leg_distance_km: float,
        fuel_tanks: dict[str, float],
    ) -> tuple[bool, float, float]:
        """Execute a travel leg, returning (success, traveled_km, fuel_used_liters)."""
        required_fuel = self.fuel_service.estimate_fuel_consumed(
            distance_km=leg_distance_km,
            fuel_rate_liters_per_km=vehicle.fuel_consumption_rate,
            current_load_kg=vehicle.current_load_kg,
        )

        if vehicle.vehicle_id not in fuel_tanks:
            return True, leg_distance_km, required_fuel

        available_fuel = fuel_tanks[vehicle.vehicle_id]
        if available_fuel >= required_fuel:
            fuel_tanks[vehicle.vehicle_id] = round(available_fuel - required_fuel, 4)
            return True, leg_distance_km, required_fuel

        # Fuel exhaustion: travel as far as remaining fuel permits
        reachable_km = self.fuel_service.max_reachable_distance_km(
            available_fuel_liters=available_fuel,
            fuel_rate_liters_per_km=vehicle.fuel_consumption_rate,
            current_load_kg=vehicle.current_load_kg,
        )
        traveled_km = min(leg_distance_km, reachable_km)
        fuel_tanks[vehicle.vehicle_id] = 0.0
        return False, round(traveled_km, 2), round(available_fuel, 4)

    def _collect_at_stop(self, vehicle: Vehicle, stop: dict[str, Any]) -> float:
        """Collect waste from a bin and update bin + vehicle states."""
        bin_obj = self.town.get_bin(stop["bin_id"])
        requested_kg = float(stop.get("waste_weight_kg", bin_obj.current_waste_kg))
        collectable = min(
            requested_kg,
            bin_obj.current_waste_kg,
            vehicle.available_capacity_kg,
        )
        collectable = max(0.0, round(collectable, 2))

        bin_obj.current_waste_kg = max(
            0.0, round(bin_obj.current_waste_kg - collectable, 2)
        )
        if bin_obj.fill_percentage >= 90.0:
            bin_obj.status = BinStatus.FULL
        elif bin_obj.fill_percentage >= 50.0:
            bin_obj.status = BinStatus.NEEDS_COLLECTION
        else:
            bin_obj.status = BinStatus.NORMAL

        vehicle.current_load_kg = round(vehicle.current_load_kg + collectable, 2)

        if self.fleet_planner is not None:
            self.fleet_planner.mark_request_completed(bin_obj.bin_id)

        if self.message_bus is not None:
            completed_payload = {
                "bin_id": bin_obj.bin_id,
                "location": bin_obj.location,
                "collected_kg": collectable,
            }
            for receiver in ("DynamicRouteFleetPlanner", "BinSensorAgent"):
                self.message_bus.publish(
                    AgentMessage(
                        sender=vehicle.vehicle_id,
                        receiver=receiver,
                        message_type=MessageType.COMPLETED,
                        data=dict(completed_payload),
                    )
                )

        return collectable

    @staticmethod
    def _apply_failure_status(vehicle: Vehicle, failure_type: str) -> None:
        """Update vehicle status based on failure type."""
        if failure_type in ("breakdown", "fuel_exhaustion"):
            vehicle.vehicle_status = VehicleStatus.MAINTENANCE
        else:
            vehicle.vehicle_status = VehicleStatus.IDLE

    @staticmethod
    def _build_unfinished(
        remaining_stops: list[dict[str, Any]], reason: str
    ) -> list[dict[str, Any]]:
        """Attach failure reason to unvisited stops."""
        return [
            {
                **stop,
                "reason": reason,
            }
            for stop in remaining_stops
        ]
