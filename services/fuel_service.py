"""Fuel consumption estimation service for simulated waste collection vehicles.

Note: All values produced by this module are simplified simulation estimates
for planning and testing, not real-world measured fuel consumption values.
"""

from typing import Any

from models import Vehicle


SIMULATED_FUEL_NOTE = (
    "Simulated fuel estimate (not a real measured fuel value)."
)


class FuelService:
    """Estimates vehicle fuel consumption using a transparent linear model.

    Base model:
        fuel_consumed_liters = distance_km * fuel_rate_liters_per_km

    Optional load-dependent extension (disabled when load_factor_per_kg == 0):
        multiplier = 1.0 + (current_load_kg * load_factor_per_kg)
        fuel_consumed_liters = distance_km * fuel_rate_liters_per_km * multiplier
    """

    def __init__(self, load_factor_per_kg: float = 0.0) -> None:
        """Initialize the fuel service with an optional load-dependent factor."""
        if load_factor_per_kg < 0:
            raise ValueError("load_factor_per_kg cannot be negative.")
        self.load_factor_per_kg = float(load_factor_per_kg)

    def estimate_fuel_consumed(
        self,
        distance_km: float,
        fuel_rate_liters_per_km: float,
        current_load_kg: float = 0.0,
        load_factor_per_kg: float | None = None,
    ) -> float:
        """Estimate simulated fuel consumption in liters for a travel leg."""
        if distance_km < 0:
            raise ValueError("distance_km cannot be negative.")
        if fuel_rate_liters_per_km < 0:
            raise ValueError("fuel_rate_liters_per_km cannot be negative.")
        if current_load_kg < 0:
            raise ValueError("current_load_kg cannot be negative.")

        factor = (
            self.load_factor_per_kg
            if load_factor_per_kg is None
            else float(load_factor_per_kg)
        )
        if factor < 0:
            raise ValueError("load_factor_per_kg cannot be negative.")

        load_multiplier = 1.0 + (float(current_load_kg) * factor)
        liters = float(distance_km) * float(fuel_rate_liters_per_km) * load_multiplier
        return round(liters, 4)

    def estimate_for_vehicle(
        self,
        vehicle: Vehicle,
        distance_km: float,
        load_factor_per_kg: float | None = None,
    ) -> dict[str, Any]:
        """Estimate simulated fuel consumption for a specific Vehicle."""
        if not isinstance(vehicle, Vehicle):
            raise TypeError("vehicle must be a Vehicle instance.")

        liters = self.estimate_fuel_consumed(
            distance_km=distance_km,
            fuel_rate_liters_per_km=vehicle.fuel_consumption_rate,
            current_load_kg=vehicle.current_load_kg,
            load_factor_per_kg=load_factor_per_kg,
        )
        return {
            "vehicle_id": vehicle.vehicle_id,
            "distance_km": round(float(distance_km), 2),
            "fuel_rate_liters_per_km": vehicle.fuel_consumption_rate,
            "current_load_kg": vehicle.current_load_kg,
            "fuel_consumed_liters": liters,
            "is_simulated_estimate": True,
            "note": SIMULATED_FUEL_NOTE,
        }

    def max_reachable_distance_km(
        self,
        available_fuel_liters: float,
        fuel_rate_liters_per_km: float,
        current_load_kg: float = 0.0,
        load_factor_per_kg: float | None = None,
    ) -> float:
        """Return the maximum simulated distance (km) reachable on available fuel."""
        if available_fuel_liters < 0:
            raise ValueError("available_fuel_liters cannot be negative.")
        if fuel_rate_liters_per_km < 0:
            raise ValueError("fuel_rate_liters_per_km cannot be negative.")
        if current_load_kg < 0:
            raise ValueError("current_load_kg cannot be negative.")

        factor = (
            self.load_factor_per_kg
            if load_factor_per_kg is None
            else float(load_factor_per_kg)
        )
        if factor < 0:
            raise ValueError("load_factor_per_kg cannot be negative.")

        effective_rate = float(fuel_rate_liters_per_km) * (
            1.0 + float(current_load_kg) * factor
        )
        if effective_rate == 0:
            return float("inf")
        return round(float(available_fuel_liters) / effective_rate, 4)
