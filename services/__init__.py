"""External service integrations for the SmartWaste Multi-Agent System."""

from services.fuel_service import FuelService, SIMULATED_FUEL_NOTE
from services.gemini_service import (
    CitizenReportSchema,
    GeminiConfig,
    GeminiService,
    GeminiServiceError,
)

__all__ = [
    "CitizenReportSchema",
    "FuelService",
    "GeminiConfig",
    "GeminiService",
    "GeminiServiceError",
    "SIMULATED_FUEL_NOTE",
]
