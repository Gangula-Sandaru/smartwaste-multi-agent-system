"""Vehicle domain model representing a waste collection truck."""

from dataclasses import dataclass

from models.enums import VehicleStatus


@dataclass
class Vehicle:
    """Represents a waste collection vehicle in the fleet."""

    vehicle_id: str
    capacity_kg: float
    current_load_kg: float
    current_location: str
    vehicle_status: VehicleStatus = VehicleStatus.IDLE
    fuel_consumption_rate: float = 0.35  # Liters per kilometer

    def __post_init__(self) -> None:
        """Validate vehicle fields after initialization."""
        if not self.vehicle_id.strip():
            raise ValueError("vehicle_id must not be empty.")
        if not self.current_location.strip():
            raise ValueError("current_location must not be empty.")
        if self.capacity_kg <= 0:
            raise ValueError("capacity_kg must be greater than 0.")
        if self.current_load_kg < 0:
            raise ValueError("current_load_kg cannot be negative.")
        if self.current_load_kg > self.capacity_kg:
            raise ValueError("current_load_kg cannot exceed capacity_kg.")
        if self.fuel_consumption_rate < 0:
            raise ValueError("fuel_consumption_rate cannot be negative.")

    @property
    def available_capacity_kg(self) -> float:
        """Return remaining waste capacity in kilograms."""
        return round(self.capacity_kg - self.current_load_kg, 2)
