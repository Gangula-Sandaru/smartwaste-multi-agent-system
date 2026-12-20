"""Tests for Module 9: LangGraph Citizen Reporting Workflow."""

import unittest

from ai_workflow import (
    CitizenReportWorkflow,
    ToolExecutionError,
    WasteWorkflowTools,
)
from communication import MessageBus, MessageType
from environment.sample_data import create_sample_town
from services import GeminiConfig, GeminiService
from validation import CitizenReportValidator


class _FailingGeminiClient:
    """Mock Gemini client raising a timeout error."""

    def __init__(self) -> None:
        self.models = self

    def generate_content(self, **kwargs) -> None:
        raise TimeoutError("Gemini API timed out.")


class _FailingDispatchTools(WasteWorkflowTools):
    """Subclass simulating a tool failure during collection request creation."""

    def create_collection_request(self, **kwargs) -> dict:
        raise ToolExecutionError("Simulated MessageBus dispatch outage.")


class TestAIWorkflow(unittest.TestCase):
    """Verify LangGraph node transitions, tools, and error paths."""

    def setUp(self) -> None:
        self.town = create_sample_town()
        self.bus = MessageBus()
        self.gemini = GeminiService(simulation_mode=True)

    def test_valid_report_reaches_collection_request_and_dispatches(self) -> None:
        """Valid complaint routes extract -> validate -> create_collection_request."""
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=self.gemini,
            message_bus=self.bus,
        )

        result = workflow.run(
            "The garbage bin at the Hospital is overflowing, please collect urgently!"
        )

        self.assertEqual(
            result["node_trace"],
            ["extract", "validate", "create_collection_request"],
        )
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["status"], "collection_requested")
        self.assertIsNotNone(result["collection_request"])
        self.assertEqual(result["collection_request"]["bin_id"], "BIN-002")
        self.assertEqual(result["collection_request"]["priority"], "HIGH")
        self.assertEqual(
            [t["tool"] for t in result["tool_calls"]],
            [
                "find_bin_by_location",
                "check_bin_status",
                "create_collection_request",
            ],
        )

        inbox = self.bus.receive(
            "DynamicRouteFleetPlanner",
            message_type=MessageType.COLLECTION_REQUEST,
        )
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0].data["bin_id"], "BIN-002")

    def test_invalid_report_routes_to_clarification(self) -> None:
        """Ambiguous complaint routes extract -> validate -> request_clarification."""
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=self.gemini,
            message_bus=self.bus,
        )

        result = workflow.run("Something looks weird over there.")

        self.assertEqual(
            result["node_trace"],
            ["extract", "validate", "request_clarification"],
        )
        self.assertFalse(result["is_valid"])
        self.assertEqual(result["status"], "needs_clarification")
        self.assertIsNone(result["collection_request"])
        self.assertEqual(
            result["clarification_message"],
            "Could you please clarify?\n"
            "- Where did you notice the issue?\n"
            "- What exactly is happening?",
        )
        self.assertEqual(self.bus.receive("DynamicRouteFleetPlanner"), [])

    def test_clarification_conversation_follow_up_completes_request(self) -> None:
        """Follow-up clarification completes report and formats confirmation."""
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=self.gemini,
            message_bus=self.bus,
        )

        first = workflow.run("Something looks weird over there.")
        self.assertEqual(first["status"], "needs_clarification")

        second = workflow.run(
            "At the bus station. Garbage is overflowing.",
            previous_report=first.get("extracted_report"),
            conversation_history=[
                {"role": "user", "content": "Something looks weird over there."},
                {"role": "assistant", "content": first["clarification_message"]},
            ],
        )

        self.assertTrue(second["is_valid"])
        self.assertEqual(second["status"], "collection_requested")
        self.assertEqual(second["collection_request"]["bin_id"], "BIN-005")
        self.assertEqual(
            second["confirmation_message"],
            "Report understood\nBus Station → Overflowing bin → Collection request.",
        )

    def test_clarification_merges_partial_turns(self) -> None:
        """Partial follow-up merges location with problem from earlier turn."""
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=self.gemini,
            message_bus=self.bus,
        )

        first = workflow.run("Garbage is overflowing.")
        self.assertEqual(first["status"], "needs_clarification")
        self.assertEqual(
            first["clarification_message"],
            "Could you please clarify?\n- Where did you notice the issue?",
        )

        second = workflow.run(
            "At the bus station.",
            previous_report=first.get("extracted_report"),
            conversation_history=[
                {"role": "user", "content": "Garbage is overflowing."},
                {"role": "assistant", "content": first["clarification_message"]},
            ],
        )
        self.assertTrue(second["is_valid"])
        self.assertEqual(second["status"], "collection_requested")
        self.assertEqual(second["collection_request"]["location"], "Bus Station")

    def test_gemini_api_failure_routes_to_error_handler(self) -> None:
        """API failure with fallback disabled routes extract -> error_handler."""
        failing_gemini = GeminiService(
            config=GeminiConfig(fallback_to_simulation=False),
            client=_FailingGeminiClient(),
        )
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=failing_gemini,
            message_bus=self.bus,
        )

        result = workflow.run(
            "The garbage bin at the Hospital is overflowing."
        )

        self.assertEqual(result["node_trace"], ["extract", "error_handler"])
        self.assertEqual(result["status"], "api_error")
        self.assertIn("timed out", result["error_message"])
        self.assertIsNone(result["collection_request"])
        self.assertEqual(self.bus.receive("DynamicRouteFleetPlanner"), [])

    def test_tool_failure_routes_to_error_handler(self) -> None:
        """Tool failure routes extract -> validate -> create_collection_request -> error_handler."""
        failing_tools = _FailingDispatchTools(
            town=self.town,
            message_bus=self.bus,
        )
        workflow = CitizenReportWorkflow(
            town=self.town,
            gemini_service=self.gemini,
            tools=failing_tools,
            message_bus=self.bus,
        )

        result = workflow.run(
            "The bin near the Town Market is overflowing, please collect."
        )

        self.assertEqual(
            result["node_trace"],
            ["extract", "validate", "create_collection_request", "error_handler"],
        )
        self.assertEqual(result["status"], "tool_error")
        self.assertIn("Simulated MessageBus dispatch outage", result["error_message"])
        self.assertIsNone(result["collection_request"])

    def test_controlled_tools_reject_unpermitted_arguments(self) -> None:
        """Controlled tools validate arguments and reject unknown bins/priorities."""
        tools = WasteWorkflowTools(town=self.town, message_bus=self.bus)

        with self.assertRaises(ToolExecutionError):
            tools.find_bin_by_location("Unknown Place")

        with self.assertRaises(ToolExecutionError):
            tools.check_bin_status("BIN-999")

        with self.assertRaises(ToolExecutionError):
            tools.create_collection_request(
                bin_id="BIN-001",
                location="Town Market",
                priority="SUPER_URGENT",
                problem="overflowing_bin",
                urgency="high",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
