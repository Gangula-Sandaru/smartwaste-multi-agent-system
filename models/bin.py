"""Bin domain model representing a smart garbage bin."""

from dataclasses import dataclass

from models.enums import BinStatus, WasteType


@dataclass
class Bin:
    """Represents a monitored garbage bin at a town location."""

    bin_id: str
    location: str
    waste_capacity_kg: float
    current_waste_kg: float
    waste_type: WasteType
    status: BinStatus = BinStatus.NORMAL

    def __post_init__(self) -> None:
        """Validate bin fields after initialization."""
        if not self.bin_id.strip():
            raise ValueError("bin_id must not be empty.")
        if not self.location.strip():
            raise ValueError("location must not be empty.")
        if self.waste_capacity_kg <= 0:
            raise ValueError("waste_capacity_kg must be greater than 0.")
        if self.current_waste_kg < 0:
            raise ValueError("current_waste_kg cannot be negative.")
        if self.current_waste_kg > self.waste_capacity_kg:
            raise ValueError(
                "current_waste_kg cannot exceed waste_capacity_kg."
            )

    @property
    def fill_percentage(self) -> float:
        """Return the current fill level as a percentage (0.0 to 100.0)."""
        return round((self.current_waste_kg / self.waste_capacity_kg) * 100.0, 2)
