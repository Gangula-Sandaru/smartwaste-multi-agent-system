"""Waste domain model representing a batch of collected waste."""

from dataclasses import dataclass

from models.enums import WasteType


@dataclass
class Waste:
    """Represents a specific quantity of waste collected from a bin."""

    waste_id: str
    waste_type: WasteType
    weight_kg: float
    source_bin_id: str

    def __post_init__(self) -> None:
        """Validate waste fields after initialization."""
        if not self.waste_id.strip():
            raise ValueError("waste_id must not be empty.")
        if not self.source_bin_id.strip():
            raise ValueError("source_bin_id must not be empty.")
        if self.weight_kg <= 0:
            raise ValueError("weight_kg must be greater than 0.")
