"""Sample data factory for initializing a simulated town environment."""

from environment.town import Town
from models import Bin, BinStatus, Vehicle, VehicleStatus, WasteType


def create_sample_town() -> Town:
    """Create and return a sample town with five bins and two vehicles."""
    locations = [
        "Waste Depot",
        "Town Market",
        "Hospital",
        "School",
        "Residential Area",
        "Bus Station",
    ]
    town = Town(name="GreenVille", locations=locations)

    sample_bins = [
        Bin(
            bin_id="BIN-001",
            location="Town Market",
            waste_capacity_kg=100.0,
            current_waste_kg=90.0,
            waste_type=WasteType.ORGANIC,
            status=BinStatus.NEEDS_COLLECTION,
        ),
        Bin(
            bin_id="BIN-002",
            location="Hospital",
            waste_capacity_kg=80.0,
            current_waste_kg=60.0,
            waste_type=WasteType.HAZARDOUS,
            status=BinStatus.NEEDS_COLLECTION,
        ),
        Bin(
            bin_id="BIN-003",
            location="School",
            waste_capacity_kg=120.0,
            current_waste_kg=60.0,
            waste_type=WasteType.RECYCLABLE,
            status=BinStatus.NORMAL,
        ),
        Bin(
            bin_id="BIN-004",
            location="Residential Area",
            waste_capacity_kg=150.0,
            current_waste_kg=30.0,
            waste_type=WasteType.GENERAL,
            status=BinStatus.NORMAL,
        ),
        Bin(
            bin_id="BIN-005",
            location="Bus Station",
            waste_capacity_kg=100.0,
            current_waste_kg=85.0,
            waste_type=WasteType.GENERAL,
            status=BinStatus.NEEDS_COLLECTION,
        ),
    ]

    for bin_obj in sample_bins:
        town.add_bin(bin_obj)

    sample_vehicles = [
        Vehicle(
            vehicle_id="VEH-001",
            capacity_kg=500.0,
            current_load_kg=0.0,
            current_location="Waste Depot",
            vehicle_status=VehicleStatus.IDLE,
            fuel_consumption_rate=0.35,
        ),
        Vehicle(
            vehicle_id="VEH-002",
            capacity_kg=800.0,
            current_load_kg=0.0,
            current_location="Waste Depot",
            vehicle_status=VehicleStatus.IDLE,
            fuel_consumption_rate=0.45,
        ),
    ]

    for vehicle in sample_vehicles:
        town.add_vehicle(vehicle)

    return town
