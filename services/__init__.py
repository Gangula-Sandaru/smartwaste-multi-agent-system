"""External service integrations for the SmartWaste Multi-Agent System."""

from services.gemini_service import (
    CitizenReportSchema,
    GeminiConfig,
    GeminiService,
    GeminiServiceError,
)

__all__ = [
    "CitizenReportSchema",
    "GeminiConfig",
    "GeminiService",
    "GeminiServiceError",
]
