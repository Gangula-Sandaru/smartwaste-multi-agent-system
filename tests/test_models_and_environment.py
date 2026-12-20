"""Independent tests for Module 1: Models and Town Environment."""

import unittest

from environment import Town, create_sample_town
from models import Bin, BinStatus, Vehicle, VehicleStatus, Waste, WasteType


class TestModelsAndEnvironment(unittest.TestCase):
    """Verify domain model validation and town environment behavior."""

    def test_sample_town_overview_and_capacities(self) -> None:
        """Load the sample town, print bins/vehicles, and verify capacities."""
        town = create_sample_town()

        bins = town.get_all_bins()
        vehicles = town.get_all_vehicles()

        self.assertEqual(len(bins), 5)
        self.assertEqual(len(vehicles), 2)

        print("\n=== Town Bins ===")
        for bin_obj in bins:
            print(
                f"{bin_obj.bin_id} | {bin_obj.location} | "
                f"{bin_obj.waste_type.value} | "
                f"{bin_obj.current_waste_kg}/{bin_obj.waste_capacity_kg} kg | "
                f"Fill: {bin_obj.fill_percentage}% | "
                f"Status: {bin_obj.status.value}"
            )
            self.assertGreaterEqual(bin_obj.fill_percentage, 0.0)
            self.assertLessEqual(bin_obj.fill_percentage, 100.0)

        print("\n=== Town Vehicles ===")
        for vehicle in vehicles:
            print(
                f"{vehicle.vehicle_id} | Location: {vehicle.current_location} | "
                f"Load: {vehicle.current_load_kg}/{vehicle.capacity_kg} kg | "
                f"Available: {vehicle.available_capacity_kg} kg | "
                f"Status: {vehicle.vehicle_status.value}"
            )
            self.assertGreater(vehicle.capacity_kg, 0.0)
            self.assertGreaterEqual(vehicle.available_capacity_kg, 0.0)
            self.assertLessEqual(vehicle.current_load_kg, vehicle.capacity_kg)

        # Verify total fleet capacity can hold all current waste in town
        total_waste = sum(b.current_waste_kg for b in bins)
        total_vehicle_capacity = sum(v.capacity_kg for v in vehicles)
        self.assertGreaterEqual(total_vehicle_capacity, total_waste)

    def test_bin_validation(self) -> None:
        """Ensure Bin rejects negative waste, invalid capacity, and overflow."""
        with self.assertRaises(ValueError):
            Bin("B1", "Town Market", 0.0, 0.0, WasteType.GENERAL)

        with self.assertRaises(ValueError):
            Bin("B2", "Town Market", 100.0, -5.0, WasteType.GENERAL)

        with self.assertRaises(ValueError):
            Bin("B3", "Town Market", 100.0, 120.0, WasteType.GENERAL)

    def test_vehicle_validation(self) -> None:
        """Ensure Vehicle rejects invalid capacities and negative loads."""
        with self.assertRaises(ValueError):
            Vehicle("V1", -100.0, 0.0, "Waste Depot")

        with self.assertRaises(ValueError):
            Vehicle("V2", 500.0, -10.0, "Waste Depot")

        with self.assertRaises(ValueError):
            Vehicle("V3", 500.0, 600.0, "Waste Depot")

        with self.assertRaises(ValueError):
            Vehicle(
                "V4",
                500.0,
                0.0,
                "Waste Depot",
                VehicleStatus.IDLE,
                fuel_consumption_rate=-0.2,
            )

    def test_waste_validation(self) -> None:
        """Ensure Waste rejects non-positive weight and empty identifiers."""
        valid_waste = Waste("W-001", WasteType.ORGANIC, 25.5, "BIN-001")
        self.assertEqual(valid_waste.weight_kg, 25.5)

        with self.assertRaises(ValueError):
            Waste("W-002", WasteType.ORGANIC, -3.0, "BIN-001")

        with self.assertRaises(ValueError):
            Waste("W-003", WasteType.ORGANIC, 0.0, "BIN-001")

    def test_town_location_and_duplicate_guards(self) -> None:
        """Ensure Town rejects unknown locations and duplicate IDs."""
        town = Town("TestTown", ["Depot", "Park"])
        bin_one = Bin("B1", "Park", 50.0, 10.0, WasteType.RECYCLABLE)
        town.add_bin(bin_one)

        with self.assertRaises(ValueError):
            town.add_bin(bin_one)

        with self.assertRaises(ValueError):
            town.add_bin(
                Bin("B2", "Unknown Place", 50.0, 10.0, WasteType.GENERAL)
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
