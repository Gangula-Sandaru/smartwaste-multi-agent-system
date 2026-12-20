"""Citizen report handler that coordinates extraction and validation."""

from dataclasses import dataclass
from typing import Any, Protocol

from services.gemini_service import GeminiService


class ReportValidator(Protocol):
    """Contract for the future validation module."""

    def validate(self, report: dict[str, Any]) -> dict[str, Any]:
        """Validate a structured citizen report and return validation output."""
        ...


@dataclass
class CitizenReportResult:
    """Structured result returned by CitizenReportHandler."""

    raw_message: str
    report: dict[str, str]
    source: str
    error: str | None
    validation_result: dict[str, Any] | None = None


class CitizenReportHandler:
    """Accepts natural-language citizen complaints and delegates processing."""

    def __init__(
        self,
        gemini_service: GeminiService,
        validator: ReportValidator | None = None,
    ) -> None:
        """Initialize with a GeminiService and an optional ReportValidator."""
        self.gemini_service = gemini_service
        self.validator = validator

    def handle_message(self, message: str) -> CitizenReportResult:
        """Extract structured data from a citizen message and pass to validator."""
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Citizen message must not be empty.")

        extraction = self.gemini_service.extract_citizen_report(message)
        structured_report = extraction["report"]

        validation_output: dict[str, Any] | None = None
        if self.validator is not None:
            validation_output = self.validator.validate(structured_report)

        return CitizenReportResult(
            raw_message=message,
            report=structured_report,
            source=extraction["source"],
            error=extraction.get("error"),
            validation_result=validation_output,
        )
