"""Town environment that manages locations, bins, and collection vehicles."""

from models import Bin, Vehicle


class Town:
    """Simulated town holding waste bins, collection vehicles, and locations."""

    def __init__(self, name: str, locations: list[str] | None = None) -> None:
        """Initialize a town with a name and an optional list of locations."""
        if not name.strip():
            raise ValueError("Town name must not be empty.")
        self.name: str = name
        self._locations: list[str] = []
        self._bins: dict[str, Bin] = {}
        self._vehicles: dict[str, Vehicle] = {}

        if locations:
            for loc in locations:
                self.add_location(loc)

    def add_location(self, location: str) -> None:
        """Register a valid location name in the town."""
        clean_loc = location.strip()
        if not clean_loc:
            raise ValueError("Location name must not be empty.")
        if clean_loc not in self._locations:
            self._locations.append(clean_loc)

    def add_bin(self, bin_obj: Bin) -> None:
        """Add a garbage bin to the town after validating its ID and location."""
        if bin_obj.bin_id in self._bins:
            raise ValueError(f"Duplicate bin_id: '{bin_obj.bin_id}'.")
        if bin_obj.location not in self._locations:
            raise ValueError(
                f"Unknown location '{bin_obj.location}' for bin '{bin_obj.bin_id}'."
            )
        self._bins[bin_obj.bin_id] = bin_obj

    def add_vehicle(self, vehicle: Vehicle) -> None:
        """Add a collection vehicle after validating its ID and location."""
        if vehicle.vehicle_id in self._vehicles:
            raise ValueError(f"Duplicate vehicle_id: '{vehicle.vehicle_id}'.")
        if vehicle.current_location not in self._locations:
            raise ValueError(
                f"Unknown location '{vehicle.current_location}' "
                f"for vehicle '{vehicle.vehicle_id}'."
            )
        self._vehicles[vehicle.vehicle_id] = vehicle

    def get_bin(self, bin_id: str) -> Bin:
        """Return a bin by its ID, or raise KeyError if not found."""
        if bin_id not in self._bins:
            raise KeyError(f"Bin '{bin_id}' not found in town '{self.name}'.")
        return self._bins[bin_id]

    def get_vehicle(self, vehicle_id: str) -> Vehicle:
        """Return a vehicle by its ID, or raise KeyError if not found."""
        if vehicle_id not in self._vehicles:
            raise KeyError(
                f"Vehicle '{vehicle_id}' not found in town '{self.name}'."
            )
        return self._vehicles[vehicle_id]

    def get_all_bins(self) -> list[Bin]:
        """Return all bins registered in the town."""
        return list(self._bins.values())

    def get_all_vehicles(self) -> list[Vehicle]:
        """Return all vehicles registered in the town."""
        return list(self._vehicles.values())

    def get_locations(self) -> list[str]:
        """Return all registered locations in the town."""
        return list(self._locations)
