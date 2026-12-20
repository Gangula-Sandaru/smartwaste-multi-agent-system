"""Module 6: Dynamic Route Fleet Planner using Google OR-Tools CVRP."""

from dataclasses import dataclass, field
import math
from typing import Any
import uuid

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from communication import AgentMessage, MessageBus, MessageType
from environment import Town
from models import Vehicle, VehicleStatus


_SCALE = 100  # Converts km / kg floats to integer units for OR-Tools

_PRIORITY_ORDER: dict[str, int] = {
    "CRITICAL": 4,
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
    "NORMAL": 1,
}

_PRIORITY_PENALTY: dict[str, int] = {
    "CRITICAL": 10_000_000,
    "HIGH": 5_000_000,
    "MEDIUM": 2_000_000,
    "LOW": 1_000_000,
    "NORMAL": 1_000_000,
}

_DEFAULT_ROAD_DISTANCES_KM: dict[tuple[str, str], float] = {
    ("Waste Depot", "Town Market"): 4.0,
    ("Waste Depot", "Hospital"): 6.0,
    ("Waste Depot", "School"): 5.0,
    ("Waste Depot", "Residential Area"): 7.0,
    ("Waste Depot", "Bus Station"): 3.5,
    ("Town Market", "Hospital"): 3.0,
    ("Town Market", "School"): 2.5,
    ("Town Market", "Residential Area"): 4.5,
    ("Town Market", "Bus Station"): 2.0,
    ("Hospital", "School"): 3.5,
    ("Hospital", "Residential Area"): 5.0,
    ("Hospital", "Bus Station"): 4.0,
    ("School", "Residential Area"): 3.0,
    ("School", "Bus Station"): 3.2,
    ("Residential Area", "Bus Station"): 4.2,
}


@dataclass
class PendingCollectionRequest:
    """Normalized collection request tracked by the fleet planner."""

    request_id: str
    bin_id: str
    location: str
    waste_weight_kg: float
    priority: str = "MEDIUM"
    source: str = "unknown"
    is_valid_bin: bool = True
    invalid_reason: str | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)


class TownDistanceMatrix:
    """Symmetric simulated road-distance matrix for town locations."""

    def __init__(
        self,
        locations: list[str],
        custom_distances: dict[tuple[str, str], float] | None = None,
        default_fallback_km: float = 5.0,
    ) -> None:
        """Build a symmetric distance lookup from known or custom distances."""
        self.locations = list(locations)
        self.default_fallback_km = float(default_fallback_km)
        self._distances: dict[tuple[str, str], float] = {}

        for (a, b), dist in _DEFAULT_ROAD_DISTANCES_KM.items():
            self._set_symmetric(a, b, dist)

        if custom_distances:
            for (a, b), dist in custom_distances.items():
                if dist < 0:
                    raise ValueError(
                        f"Distance between '{a}' and '{b}' cannot be negative."
                    )
                self._set_symmetric(a, b, float(dist))

    def _set_symmetric(self, loc_a: str, loc_b: str, distance_km: float) -> None:
        """Store a symmetric road distance between two locations."""
        self._distances[(loc_a, loc_b)] = distance_km
        self._distances[(loc_b, loc_a)] = distance_km

    def get_distance(self, loc_a: str, loc_b: str) -> float:
        """Return road distance in km between two locations."""
        if loc_a == loc_b:
            return 0.0
        if (loc_a, loc_b) in self._distances:
            return self._distances[(loc_a, loc_b)]
        return self.default_fallback_km

    def to_matrix(self, locations: list[str] | None = None) -> list[list[float]]:
        """Return a 2D distance matrix for the given (or all) locations."""
        locs = locations if locations is not None else self.locations
        return [
            [self.get_distance(a, b) for b in locs]
            for a in locs
        ]


class CVRPRouteOptimizer:
    """Pure Google OR-Tools CVRP solver, decoupled from agent messaging."""

    def __init__(
        self,
        distance_matrix: TownDistanceMatrix,
        depot_location: str = "Waste Depot",
        time_limit_seconds: int = 2,
    ) -> None:
        """Initialize the CVRP optimizer with a distance matrix and depot."""
        self.distance_matrix = distance_matrix
        self.depot_location = depot_location
        self.time_limit_seconds = max(1, int(time_limit_seconds))

    def optimize(
        self,
        requests: list[PendingCollectionRequest],
        vehicles: list[Vehicle],
    ) -> dict[str, Any]:
        """Solve capacitated vehicle routing for valid requests and idle vehicles."""
        unassigned: list[dict[str, Any]] = []
        valid_requests: list[PendingCollectionRequest] = []

        for req in requests:
            if not req.is_valid_bin:
                unassigned.append(
                    {
                        "request_id": req.request_id,
                        "bin_id": req.bin_id,
                        "location": req.location,
                        "waste_weight_kg": req.waste_weight_kg,
                        "priority": req.priority,
                        "reason": req.invalid_reason or "Invalid or unknown bin.",
                    }
                )
            else:
                valid_requests.append(req)

        if not valid_requests:
            return {
                "vehicle_assignments": [],
                "total_route_distance_km": 0.0,
                "total_estimated_load_kg": 0.0,
                "unassigned_requests": unassigned,
            }

        if not vehicles:
            for req in valid_requests:
                unassigned.append(
                    {
                        "request_id": req.request_id,
                        "bin_id": req.bin_id,
                        "location": req.location,
                        "waste_weight_kg": req.waste_weight_kg,
                        "priority": req.priority,
                        "reason": "No available vehicles.",
                    }
                )
            return {
                "vehicle_assignments": [],
                "total_route_distance_km": 0.0,
                "total_estimated_load_kg": 0.0,
                "unassigned_requests": unassigned,
            }

        max_vehicle_cap = max(v.available_capacity_kg for v in vehicles)
        feasible_requests: list[PendingCollectionRequest] = []
        for req in valid_requests:
            if req.waste_weight_kg > max_vehicle_cap:
                unassigned.append(
                    {
                        "request_id": req.request_id,
                        "bin_id": req.bin_id,
                        "location": req.location,
                        "waste_weight_kg": req.waste_weight_kg,
                        "priority": req.priority,
                        "reason": (
                            f"Waste load ({req.waste_weight_kg} kg) exceeds maximum "
                            f"available vehicle capacity ({max_vehicle_cap} kg)."
                        ),
                    }
                )
            else:
                feasible_requests.append(req)

        if not feasible_requests:
            return {
                "vehicle_assignments": [],
                "total_route_distance_km": 0.0,
                "total_estimated_load_kg": 0.0,
                "unassigned_requests": unassigned,
            }

        # Build node tables: node 0 is depot, followed by any distinct vehicle starts,
        # followed by one node per feasible collection request.
        node_locations: list[str] = [self.depot_location]
        location_to_base_idx: dict[str, int] = {self.depot_location: 0}
        starts: list[int] = []
        ends: list[int] = []

        for vehicle in vehicles:
            start_loc = vehicle.current_location
            if start_loc not in location_to_base_idx:
                location_to_base_idx[start_loc] = len(node_locations)
                node_locations.append(start_loc)
            starts.append(location_to_base_idx[start_loc])
            ends.append(0)

        node_demands: list[int] = [0] * len(node_locations)
        request_node_map: dict[int, PendingCollectionRequest] = {}
        for req in feasible_requests:
            node_idx = len(node_locations)
            node_locations.append(req.location)
            node_demands.append(max(0, math.ceil(req.waste_weight_kg * _SCALE)))
            request_node_map[node_idx] = req

        vehicle_capacities = [
            max(0, math.floor(v.available_capacity_kg * _SCALE))
            for v in vehicles
        ]

        manager = pywrapcp.RoutingIndexManager(
            len(node_locations), len(vehicles), starts, ends
        )
        routing = pywrapcp.RoutingModel(manager)

        def distance_callback(from_index: int, to_index: int) -> int:
            from_node = manager.IndexToNode(from_index)
            to_node = manager.IndexToNode(to_index)
            dist_km = self.distance_matrix.get_distance(
                node_locations[from_node], node_locations[to_node]
            )
            return int(round(dist_km * _SCALE))

        transit_idx = routing.RegisterTransitCallback(distance_callback)
        routing.SetArcCostEvaluatorOfAllVehicles(transit_idx)

        def demand_callback(from_index: int) -> int:
            from_node = manager.IndexToNode(from_index)
            return node_demands[from_node]

        demand_idx = routing.RegisterUnaryTransitCallback(demand_callback)
        routing.AddDimensionWithVehicleCapacity(
            demand_idx,
            0,
            vehicle_capacities,
            True,
            "Capacity",
        )

        for node_idx, req in request_node_map.items():
            penalty = _PRIORITY_PENALTY.get(req.priority.upper(), 1_000_000)
            routing.AddDisjunction([manager.NodeToIndex(node_idx)], penalty)

        search_params = pywrapcp.DefaultRoutingSearchParameters()
        search_params.first_solution_strategy = (
            routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
        )
        search_params.local_search_metaheuristic = (
            routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        )
        search_params.time_limit.FromSeconds(self.time_limit_seconds)

        solution = routing.SolveWithParameters(search_params)
        if solution is None:
            for req in feasible_requests:
                unassigned.append(
                    {
                        "request_id": req.request_id,
                        "bin_id": req.bin_id,
                        "location": req.location,
                        "waste_weight_kg": req.waste_weight_kg,
                        "priority": req.priority,
                        "reason": "OR-Tools solver found no feasible route.",
                    }
                )
            return {
                "vehicle_assignments": [],
                "total_route_distance_km": 0.0,
                "total_estimated_load_kg": 0.0,
                "unassigned_requests": unassigned,
            }

        assigned_node_indices: set[int] = set()
        vehicle_assignments: list[dict[str, Any]] = []
        total_distance_km = 0.0
        total_load_kg = 0.0

        for v_idx, vehicle in enumerate(vehicles):
            index = routing.Start(v_idx)
            route_distance_scaled = 0
            route_load_kg = 0.0
            ordered_stops: list[dict[str, Any]] = []
            route_locations: list[str] = [node_locations[manager.IndexToNode(index)]]

            while not routing.IsEnd(index):
                next_index = solution.Value(routing.NextVar(index))
                route_distance_scaled += routing.GetArcCostForVehicle(
                    index, next_index, v_idx
                )
                next_node = manager.IndexToNode(next_index)
                route_locations.append(node_locations[next_node])

                if next_node in request_node_map:
                    req = request_node_map[next_node]
                    assigned_node_indices.add(next_node)
                    route_load_kg += req.waste_weight_kg
                    ordered_stops.append(
                        {
                            "request_id": req.request_id,
                            "bin_id": req.bin_id,
                            "location": req.location,
                            "waste_weight_kg": round(req.waste_weight_kg, 2),
                            "priority": req.priority,
                        }
                    )
                index = next_index

            if ordered_stops:
                route_dist_km = round(route_distance_scaled / _SCALE, 2)
                route_load_rounded = round(route_load_kg, 2)
                total_distance_km += route_dist_km
                total_load_kg += route_load_rounded
                vehicle_assignments.append(
                    {
                        "vehicle_id": vehicle.vehicle_id,
                        "start_location": vehicle.current_location,
                        "end_location": self.depot_location,
                        "ordered_stops": ordered_stops,
                        "route_locations": route_locations,
                        "total_distance_km": route_dist_km,
                        "estimated_load_kg": route_load_rounded,
                        "vehicle_capacity_kg": vehicle.capacity_kg,
                        "available_capacity_kg": vehicle.available_capacity_kg,
                    }
                )

        for node_idx, req in request_node_map.items():
            if node_idx not in assigned_node_indices:
                unassigned.append(
                    {
                        "request_id": req.request_id,
                        "bin_id": req.bin_id,
                        "location": req.location,
                        "waste_weight_kg": req.waste_weight_kg,
                        "priority": req.priority,
                        "reason": (
                            "Insufficient remaining fleet capacity to include "
                            "this stop."
                        ),
                    }
                )

        return {
            "vehicle_assignments": vehicle_assignments,
            "total_route_distance_km": round(total_distance_km, 2),
            "total_estimated_load_kg": round(total_load_kg, 2),
            "unassigned_requests": unassigned,
        }


class DynamicRouteFleetPlanner:
    """Agent that receives collection requests, optimizes routes, and replans."""

    def __init__(
        self,
        town: Town,
        message_bus: MessageBus,
        agent_name: str = "DynamicRouteFleetPlanner",
        custom_distances: dict[tuple[str, str], float] | None = None,
        depot_location: str | None = None,
    ) -> None:
        """Initialize the planner with a Town, MessageBus, and OR-Tools solver."""
        if not isinstance(town, Town):
            raise TypeError("town must be a Town instance.")
        if not isinstance(message_bus, MessageBus):
            raise TypeError("message_bus must be a MessageBus instance.")
        if not isinstance(agent_name, str) or not agent_name.strip():
            raise ValueError("agent_name must be a non-empty string.")

        self.town = town
        self.message_bus = message_bus
        self.agent_name = agent_name.strip()

        locations = town.get_locations()
        if depot_location is not None:
            self.depot_location = depot_location
        elif "Waste Depot" in locations:
            self.depot_location = "Waste Depot"
        elif locations:
            self.depot_location = locations[0]
        else:
            raise ValueError("Town must have at least one location.")

        self.distance_matrix = TownDistanceMatrix(
            locations=locations,
            custom_distances=custom_distances,
        )
        self.optimizer = CVRPRouteOptimizer(
            distance_matrix=self.distance_matrix,
            depot_location=self.depot_location,
        )

        self._pending_requests: dict[str, PendingCollectionRequest] = {}
        self._active_assignments: dict[str, dict[str, Any]] = {}
        self._unavailable_vehicles: set[str] = set()

    def receive_requests(self) -> list[PendingCollectionRequest]:
        """Pull COLLECTION_REQUEST messages from MessageBus into pending queue."""
        messages = self.message_bus.receive(
            self.agent_name, message_type=MessageType.COLLECTION_REQUEST
        )
        ingested: list[PendingCollectionRequest] = []
        for msg in messages:
            req = self._parse_message(msg)
            self._upsert_pending_request(req)
            ingested.append(req)
        return ingested

    def get_available_vehicles(self) -> list[Vehicle]:
        """Return town vehicles that are IDLE and not marked unavailable."""
        return [
            v
            for v in self.town.get_all_vehicles()
            if v.vehicle_status == VehicleStatus.IDLE
            and v.vehicle_id not in self._unavailable_vehicles
            and v.available_capacity_kg > 0
        ]

    def get_pending_requests(self) -> list[PendingCollectionRequest]:
        """Return a snapshot of all currently pending collection requests."""
        return list(self._pending_requests.values())

    def plan_routes(self, dispatch_proposals: bool = True) -> dict[str, Any]:
        """Ingest new requests, optimize routes, and optionally send proposals."""
        self.receive_requests()
        return self.replan(dispatch_proposals=dispatch_proposals)

    def replan(self, dispatch_proposals: bool = True) -> dict[str, Any]:
        """Re-optimize routes over all pending requests and available vehicles."""
        available_vehicles = self.get_available_vehicles()
        pending_list = list(self._pending_requests.values())

        result = self.optimizer.optimize(
            requests=pending_list,
            vehicles=available_vehicles,
        )

        proposals_sent: list[AgentMessage] = []
        self._active_assignments.clear()

        for assignment in result["vehicle_assignments"]:
            vehicle_id = assignment["vehicle_id"]
            self._active_assignments[vehicle_id] = assignment

            if dispatch_proposals:
                proposal = AgentMessage(
                    sender=self.agent_name,
                    receiver=vehicle_id,
                    message_type=MessageType.PROPOSE,
                    data=assignment,
                )
                self.message_bus.publish(proposal)
                proposals_sent.append(proposal)

        result["proposals_sent"] = proposals_sent
        result["pending_request_count"] = len(self._pending_requests)
        return result

    def handle_urgent_request(
        self,
        request_data: dict[str, Any],
        sender: str = "UrgentDispatch",
        dispatch_proposals: bool = True,
    ) -> dict[str, Any]:
        """Submit an urgent collection request via the bus and immediately replan."""
        msg = AgentMessage(
            sender=sender,
            receiver=self.agent_name,
            message_type=MessageType.COLLECTION_REQUEST,
            data=dict(request_data),
        )
        self.message_bus.publish(msg)
        return self.plan_routes(dispatch_proposals=dispatch_proposals)

    def handle_vehicle_unavailable(
        self,
        vehicle_id: str,
        dispatch_proposals: bool = True,
    ) -> dict[str, Any]:
        """Mark a vehicle unavailable and replan pending requests."""
        self.town.get_vehicle(vehicle_id)  # Validate vehicle exists
        self._unavailable_vehicles.add(vehicle_id)
        self._active_assignments.pop(vehicle_id, None)
        return self.replan(dispatch_proposals=dispatch_proposals)

    def handle_vehicle_breakdown(
        self,
        vehicle_id: str,
        dispatch_proposals: bool = True,
    ) -> dict[str, Any]:
        """Handle a vehicle breakdown: set MAINTENANCE status and replan."""
        vehicle = self.town.get_vehicle(vehicle_id)
        vehicle.vehicle_status = VehicleStatus.MAINTENANCE
        self._unavailable_vehicles.add(vehicle_id)
        self._active_assignments.pop(vehicle_id, None)
        return self.replan(dispatch_proposals=dispatch_proposals)

    def mark_vehicle_available(self, vehicle_id: str) -> None:
        """Restore a vehicle to IDLE and remove it from the unavailable set."""
        vehicle = self.town.get_vehicle(vehicle_id)
        vehicle.vehicle_status = VehicleStatus.IDLE
        self._unavailable_vehicles.discard(vehicle_id)

    def mark_request_completed(self, bin_id: str) -> bool:
        """Remove a completed bin request from pending requests."""
        removed = False
        keys_to_remove = [
            key
            for key, req in self._pending_requests.items()
            if req.bin_id == bin_id
        ]
        for key in keys_to_remove:
            del self._pending_requests[key]
            removed = True
        return removed

    def _parse_message(self, msg: AgentMessage) -> PendingCollectionRequest:
        """Convert an incoming COLLECTION_REQUEST message into a tracked request."""
        data = msg.data
        request_id = str(data.get("request_id") or msg.message_id or uuid.uuid4())
        raw_bin_id = data.get("bin_id")
        bin_id = str(raw_bin_id).strip() if isinstance(raw_bin_id, str) else ""
        priority = str(
            data.get("priority") or data.get("urgency") or "MEDIUM"
        ).strip().upper()
        if priority not in _PRIORITY_ORDER:
            priority = "MEDIUM"

        location = str(data.get("location") or "unknown").strip()
        source = str(data.get("source") or msg.sender)

        if not bin_id:
            return PendingCollectionRequest(
                request_id=request_id,
                bin_id="",
                location=location,
                waste_weight_kg=0.0,
                priority=priority,
                source=source,
                is_valid_bin=False,
                invalid_reason="Collection request is missing a valid bin_id.",
                raw_data=dict(data),
            )

        try:
            bin_obj = self.town.get_bin(bin_id)
        except KeyError:
            return PendingCollectionRequest(
                request_id=request_id,
                bin_id=bin_id,
                location=location,
                waste_weight_kg=0.0,
                priority=priority,
                source=source,
                is_valid_bin=False,
                invalid_reason=f"Unknown bin_id '{bin_id}' in town '{self.town.name}'.",
                raw_data=dict(data),
            )

        raw_weight = data.get("waste_weight_kg")
        if (
            isinstance(raw_weight, (int, float))
            and not isinstance(raw_weight, bool)
            and raw_weight > 0
        ):
            weight_kg = float(raw_weight)
        else:
            weight_kg = float(bin_obj.current_waste_kg)

        return PendingCollectionRequest(
            request_id=request_id,
            bin_id=bin_obj.bin_id,
            location=bin_obj.location,
            waste_weight_kg=weight_kg,
            priority=priority,
            source=source,
            is_valid_bin=True,
            invalid_reason=None,
            raw_data=dict(data),
        )

    def _upsert_pending_request(self, req: PendingCollectionRequest) -> None:
        """Store or upgrade priority of a pending request without losing it."""
        key = req.bin_id if req.bin_id else f"invalid:{req.request_id}"
        existing = self._pending_requests.get(key)
        if existing is None:
            self._pending_requests[key] = req
            return

        if _PRIORITY_ORDER.get(req.priority, 1) > _PRIORITY_ORDER.get(
            existing.priority, 1
        ):
            existing.priority = req.priority
        if req.waste_weight_kg > existing.waste_weight_kg:
            existing.waste_weight_kg = req.waste_weight_kg
