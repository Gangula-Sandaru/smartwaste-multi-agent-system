"""Agents package for the SmartWaste Multi-Agent System."""

from agents.bin_sensor_agent import BinSensorAgent, SensorConfig
from agents.landfill_diversion_agent import (
    DestinationFacility,
    FacilityPolicy,
    LandfillDiversionAgent,
    WasteCategory,
    build_default_facility_policies,
)
from agents.route_fleet_agent import (
    CVRPRouteOptimizer,
    DynamicRouteFleetPlanner,
    PendingCollectionRequest,
    TownDistanceMatrix,
)

__all__ = [
    "BinSensorAgent",
    "CVRPRouteOptimizer",
    "DestinationFacility",
    "DynamicRouteFleetPlanner",
    "FacilityPolicy",
    "LandfillDiversionAgent",
    "PendingCollectionRequest",
    "SensorConfig",
    "TownDistanceMatrix",
    "WasteCategory",
    "build_default_facility_policies",
]
