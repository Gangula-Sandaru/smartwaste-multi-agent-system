"""Enumerations for shared domain models in the SmartWaste system."""

from enum import Enum


class WasteType(str, Enum):
    """Supported categories of waste."""

    ORGANIC = "organic"
    RECYCLABLE = "recyclable"
    GENERAL = "general"
    HAZARDOUS = "hazardous"


class BinStatus(str, Enum):
    """Operational status of a garbage bin."""

    NORMAL = "normal"
    NEEDS_COLLECTION = "needs_collection"
    FULL = "full"
    MAINTENANCE = "maintenance"


class VehicleStatus(str, Enum):
    """Operational status of a collection vehicle."""

    IDLE = "idle"
    EN_ROUTE = "en_route"
    COLLECTING = "collecting"
    RETURNING = "returning"
    MAINTENANCE = "maintenance"
