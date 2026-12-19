"""Independent tests for Module 4: Gemini-powered Citizen Reporting."""

from types import SimpleNamespace
import unittest

from citizen import CitizenReportHandler
from services import (
    CitizenReportSchema,
    GeminiConfig,
    GeminiService,
    GeminiServiceError,
)


class DummyValidator:
    """Stub validator implementing the ReportValidator contract."""

    def __init__(self) -> None:
        self.received_reports: list[dict] = []

    def validate(self, report: dict) -> dict:
        """Record the report and return a simple validation status."""
        self.received_reports.append(report)
        is_valid = report.get("location") != "unknown"
        return {"is_valid": is_valid, "checked_location": report.get("location")}


class MockSuccessClient:
    """Mock google-genai client returning a valid structured response."""

    def __init__(self) -> None:
        self.models = self

    def generate_content(self, **kwargs) -> SimpleNamespace:
        """Return a parsed CitizenReportSchema instance."""
        return SimpleNamespace(
            parsed=CitizenReportSchema(
                location="Hospital",
                problem="overflowing_bin",
                urgency="high",
                request_type="collection",
            )
        )


class MockFailingClient:
    """Mock google-genai client simulating an API timeout/error."""

    def __init__(self) -> None:
        self.models = self

    def generate_content(self, **kwargs) -> None:
        """Simulate a network timeout from the Gemini API."""
        raise TimeoutError("Gemini API request timed out after 10s.")


class TestCitizenReporting(unittest.TestCase):
    """Verify GeminiService and CitizenReportHandler behavior."""

    def test_valid_hospital_complaint_with_gemini_and_validator(self) -> None:
        """Valid hospital complaint extracts structured JSON and calls validator."""
        service = GeminiService(
            config=GeminiConfig(fallback_to_simulation=False),
            client=MockSuccessClient(),
        )
        validator = DummyValidator()
        handler = CitizenReportHandler(gemini_service=service, validator=validator)

        message = (
            "The garbage bin near the hospital is overflowing. "
            "Please collect it urgently."
        )
        result = handler.handle_message(message)

        self.assertEqual(result.source, "gemini_api")
        self.assertIsNone(result.error)
        self.assertEqual(
            result.report,
            {
                "location": "Hospital",
                "problem": "overflowing_bin",
                "urgency": "high",
                "request_type": "collection",
            },
        )
        self.assertEqual(len(validator.received_reports), 1)
        self.assertEqual(
            result.validation_result,
            {"is_valid": True, "checked_location": "Hospital"},
        )

    def test_ambiguous_complaint_in_simulation_mode(self) -> None:
        """Ambiguous complaint returns safe unknown/low/inquiry defaults."""
        service = GeminiService(simulation_mode=True)
        validator = DummyValidator()
        handler = CitizenReportHandler(gemini_service=service, validator=validator)

        result = handler.handle_message("Something looks weird over there.")

        self.assertEqual(result.source, "simulation")
        self.assertEqual(result.report["location"], "unknown")
        self.assertEqual(result.report["problem"], "unknown")
        self.assertEqual(result.report["urgency"], "low")
        self.assertEqual(result.report["request_type"], "inquiry")
        self.assertEqual(result.validation_result["is_valid"], False)

    def test_api_failure_raises_when_fallback_disabled(self) -> None:
        """API failure raises GeminiServiceError if fallback is disabled."""
        service = GeminiService(
            config=GeminiConfig(fallback_to_simulation=False),
            client=MockFailingClient(),
        )
        handler = CitizenReportHandler(gemini_service=service)

        with self.assertRaises(GeminiServiceError):
            handler.handle_message(
                "The garbage bin near the hospital is overflowing."
            )

    def test_api_failure_falls_back_to_simulation(self) -> None:
        """API failure falls back to simulation mode when enabled."""
        service = GeminiService(
            config=GeminiConfig(fallback_to_simulation=True),
            client=MockFailingClient(),
        )
        handler = CitizenReportHandler(gemini_service=service)

        result = handler.handle_message(
            "The garbage bin near the hospital is overflowing. "
            "Please collect it urgently."
        )

        self.assertEqual(result.source, "simulation_fallback")
        self.assertIn("timed out", result.error or "")
        self.assertEqual(
            result.report,
            {
                "location": "Hospital",
                "problem": "overflowing_bin",
                "urgency": "high",
                "request_type": "collection",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
