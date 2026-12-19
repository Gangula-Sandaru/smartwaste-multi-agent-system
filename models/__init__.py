"""Shared domain models for the SmartWaste Multi-Agent System."""

from models.bin import Bin
from models.enums import BinStatus, VehicleStatus, WasteType
from models.vehicle import Vehicle
from models.waste import Waste

__all__ = [
    "Bin",
    "BinStatus",
    "Vehicle",
    "VehicleStatus",
    "Waste",
    "WasteType",
]
