"""Tests for Module 5: Citizen Report Validation (independent of Gemini)."""

import unittest

from citizen import CitizenReportHandler
from communication import AgentMessage, MessageBus, MessageType
from environment.sample_data import create_sample_town
from services import GeminiService
from validation import CitizenReportValidator


class TestReportValidation(unittest.TestCase):
    """Verify Pydantic and business-rule validation for citizen reports."""

    def setUp(self) -> None:
        self.town = create_sample_town()
        self.bus = MessageBus()
        self.validator = CitizenReportValidator(
            town=self.town,
            message_bus=self.bus,
        )

    def test_valid_manual_report_accepted_and_dispatched(self) -> None:
        """Valid manual report is accepted, converted, and sent to the bus."""
        report = {
            "location": "Hospital",
            "problem": "overflowing_bin",
            "urgency": "high",
            "request_type": "collection",
        }

        result = self.validator.validate(report)

        self.assertTrue(result["is_valid"])
        self.assertEqual(result["status"], "accepted")
        self.assertIsNone(result["clarification_message"])
        self.assertEqual(result["errors"], [])
        self.assertTrue(result["dispatched"])
        self.assertIsNotNone(result["message_id"])

        req = result["collection_request"]
        self.assertIsNotNone(req)
        self.assertEqual(req["location"], "Hospital")
        self.assertEqual(req["bin_id"], "BIN-002")
        self.assertEqual(req["waste_type"], "hazardous")
        self.assertEqual(req["priority"], "HIGH")
        self.assertEqual(req["request_type"], "collection")

        inbox = self.bus.receive(
            "DynamicRouteFleetPlanner",
            message_type=MessageType.COLLECTION_REQUEST,
        )
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].data["bin_id"], "BIN-002")
        self.assertEqual(inbox[0].sender, "CitizenReportValidator")

    def test_valid_manual_report_normalizes_casing_and_whitespace(self) -> None:
        """Manual report with mixed casing/whitespace resolves to canonical location."""
        report = {
            "location": "  town market ",
            "problem": " FULL_BIN ",
            "urgency": "Medium",
            "request_type": "COLLECTION",
        }

        result = self.validator.validate(report)

        self.assertTrue(result["is_valid"])
        self.assertEqual(result["validated_report"]["location"], "Town Market")
        self.assertEqual(result["validated_report"]["problem"], "full_bin")
        self.assertEqual(result["validated_report"]["urgency"], "medium")
        self.assertEqual(result["collection_request"]["bin_id"], "BIN-001")
        self.assertEqual(result["collection_request"]["priority"], "MEDIUM")

    def test_unknown_location_rejected_safely(self) -> None:
        """Unknown location is rejected with clarification and no dispatch."""
        report = {
            "location": "Central Park",
            "problem": "overflowing_bin",
            "urgency": "high",
            "request_type": "collection",
        }

        result = self.validator.validate(report)

        self.assertFalse(result["is_valid"])
        self.assertEqual(result["status"], "rejected")
        self.assertIsNone(result["collection_request"])
        self.assertFalse(result["dispatched"])
        self.assertIn("Unknown location", result["clarification_message"])
        self.assertEqual(
            self.bus.receive("DynamicRouteFleetPlanner"), []
        )

    def test_town_location_without_bin_or_collection_area_rejected(self) -> None:
        """Location in town without a bin/collection area is rejected."""
        report = {
            "location": "Waste Depot",
            "problem": "overflowing_bin",
            "urgency": "medium",
            "request_type": "collection",
        }

        result = self.validator.validate(report)

        self.assertFalse(result["is_valid"])
        self.assertIn("does not match a known bin", result["clarification_message"])
        self.assertIsNone(result["collection_request"])

    def test_explicit_collection_area_without_bin_accepted(self) -> None:
        """Location configured as a collection area is accepted even without a bin."""
        validator = CitizenReportValidator(
            town=self.town,
            message_bus=self.bus,
            collection_areas=["Waste Depot"],
        )
        report = {
            "location": "Waste Depot",
            "problem": "illegal_dumping",
            "urgency": "high",
            "request_type": "collection",
        }

        result = validator.validate(report)

        self.assertTrue(result["is_valid"])
        self.assertIsNone(result["collection_request"]["bin_id"])
        self.assertEqual(result["collection_request"]["location"], "Waste Depot")

    def test_missing_and_placeholder_information_rejected(self) -> None:
        """Missing fields or 'unknown' placeholders trigger clarification."""
        missing_field_report = {
            "location": "School",
            "problem": "damaged_bin",
        }
        res1 = self.validator.validate(missing_field_report)
        self.assertFalse(res1["is_valid"])
        self.assertIn("urgency", res1["clarification_message"])
        self.assertIn("request_type", res1["clarification_message"])

        placeholder_report = {
            "location": "unknown",
            "problem": "unknown",
            "urgency": "low",
            "request_type": "collection",
        }
        res2 = self.validator.validate(placeholder_report)
        self.assertFalse(res2["is_valid"])
        self.assertIn("location", res2["clarification_message"])
        self.assertIn("problem", res2["clarification_message"])

    def test_invalid_urgency_and_issue_type_rejected(self) -> None:
        """Invalid urgency or issue type fails Pydantic validation safely."""
        bad_urgency = {
            "location": "School",
            "problem": "overflowing_bin",
            "urgency": "critical",
            "request_type": "collection",
        }
        res1 = self.validator.validate(bad_urgency)
        self.assertFalse(res1["is_valid"])
        self.assertIn("urgency", res1["clarification_message"])

        bad_issue = {
            "location": "School",
            "problem": "broken_streetlight",
            "urgency": "high",
            "request_type": "collection",
        }
        res2 = self.validator.validate(bad_issue)
        self.assertFalse(res2["is_valid"])
        self.assertIn("problem", res2["clarification_message"])

    def test_unsupported_request_type_rejected(self) -> None:
        """Allowed schema request_type not supported for dispatch is rejected."""
        inquiry_report = {
            "location": "Bus Station",
            "problem": "overflowing_bin",
            "urgency": "low",
            "request_type": "inquiry",
        }
        result = self.validator.validate(inquiry_report)

        self.assertFalse(result["is_valid"])
        self.assertIn("Unsupported request_type", result["clarification_message"])
        self.assertIsNone(result["collection_request"])
        self.assertFalse(result["dispatched"])

    def test_incorrect_data_formats_rejected_safely(self) -> None:
        """Non-dict reports and non-string field types do not raise exceptions."""
        for bad_input in (None, "Hospital overflowing", ["Hospital"], 42):
            res = self.validator.validate(bad_input)
            self.assertFalse(res["is_valid"])
            self.assertIsNone(res["collection_request"])

        wrong_types = {
            "location": 123,
            "problem": "overflowing_bin",
            "urgency": True,
            "request_type": ["collection"],
        }
        res = self.validator.validate(wrong_types)
        self.assertFalse(res["is_valid"])
        self.assertIn("string", res["clarification_message"])

    def test_duplicate_citizen_reports_prevented_until_completed(self) -> None:
        """Duplicate active reports are rejected until cleared by COMPLETED."""
        report = {
            "location": "Residential Area",
            "problem": "overflowing_bin",
            "urgency": "medium",
            "request_type": "collection",
        }

        first = self.validator.validate(report)
        second = self.validator.validate(report)

        self.assertTrue(first["is_valid"])
        self.assertFalse(second["is_valid"])
        self.assertTrue(second["is_duplicate"])
        self.assertEqual(second["status"], "duplicate")
        self.assertIn("Duplicate report", second["clarification_message"])

        # Only one message should have been published
        inbox = self.bus.receive("DynamicRouteFleetPlanner")
        self.assertEqual(len(inbox), 1)

        # Simulate completion notification back to CitizenReportValidator
        self.bus.publish(
            AgentMessage(
                sender="DynamicRouteFleetPlanner",
                receiver="CitizenReportValidator",
                message_type=MessageType.COMPLETED,
                data={
                    "location": "Residential Area",
                    "problem": "overflowing_bin",
                    "request_type": "collection",
                },
            )
        )

        third = self.validator.validate(report)
        self.assertTrue(third["is_valid"])
        self.assertFalse(third["is_duplicate"])

    def test_integration_with_citizen_report_handler_simulation(self) -> None:
        """End-to-end CitizenReportHandler -> CitizenReportValidator -> MessageBus."""
        gemini = GeminiService(simulation_mode=True)
        handler = CitizenReportHandler(
            gemini_service=gemini,
            validator=self.validator,
        )

        valid_res = handler.handle_message(
            "The bin near the Hospital is overflowing, please collect urgently!"
        )
        self.assertIsNotNone(valid_res.validation_result)
        self.assertTrue(valid_res.validation_result["is_valid"])
        self.assertEqual(
            valid_res.validation_result["collection_request"]["bin_id"], "BIN-002"
        )

        ambiguous_res = handler.handle_message("Something looks weird over there.")
        self.assertIsNotNone(ambiguous_res.validation_result)
        self.assertFalse(ambiguous_res.validation_result["is_valid"])
        self.assertIsNone(ambiguous_res.validation_result["collection_request"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
