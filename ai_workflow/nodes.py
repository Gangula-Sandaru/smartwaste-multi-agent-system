"""LangGraph nodes coordinating Gemini extraction, validation, and tools."""

import logging
from typing import Any

from ai_workflow.state import CitizenWorkflowState
from ai_workflow.tools import ToolExecutionError, WasteWorkflowTools
from services.gemini_service import GeminiService, GeminiServiceError
from validation.report_validator import CitizenReportValidator

logger = logging.getLogger("smartwaste.gemini")

_PLACEHOLDER_VALUES = {"", "unknown", "n/a", "na", "none", "null", "unspecified"}


def _is_placeholder(value: Any) -> bool:
    """Return True if a field value is missing or a generic placeholder."""
    if value is None:
        return True
    return str(value).strip().lower() in _PLACEHOLDER_VALUES


def _merge_reports(
    previous_report: dict[str, Any] | None,
    new_report: dict[str, Any],
) -> dict[str, Any]:
    """Preserve previously clarified fields when a follow-up omits them."""
    if not isinstance(previous_report, dict):
        return new_report

    merged = dict(new_report)
    for field in ("location", "problem"):
        if _is_placeholder(merged.get(field)) and not _is_placeholder(
            previous_report.get(field)
        ):
            merged[field] = previous_report[field]

    if _is_placeholder(merged.get("request_type")) or (
        merged.get("request_type") == "inquiry"
        and not _is_placeholder(previous_report.get("request_type"))
        and previous_report.get("request_type") != "inquiry"
    ):
        merged["request_type"] = previous_report["request_type"]

    if _is_placeholder(merged.get("urgency")) or (
        merged.get("urgency") == "low"
        and previous_report.get("urgency") in ("medium", "high")
        and _is_placeholder(new_report.get("problem"))
    ):
        merged["urgency"] = previous_report["urgency"]

    return merged


def _build_clarification_message(
    extracted: dict[str, Any] | None,
    validation_result: dict[str, Any] | None,
    fallback: str | None,
) -> str:
    """Build a conversational clarification prompt for missing or unclear fields."""
    val = validation_result or {}
    if val.get("is_duplicate") and fallback:
        return fallback

    report = extracted if isinstance(extracted, dict) else {}
    errors_text = " ".join(str(e) for e in val.get("errors", []))
    questions: list[str] = []

    if _is_placeholder(report.get("location")):
        questions.append("- Where did you notice the issue?")
    elif "Unknown location" in errors_text or "does not match a known bin" in errors_text:
        questions.append(
            "- Where did you notice the issue? (Please specify a valid town location.)"
        )

    if _is_placeholder(report.get("problem")):
        questions.append("- What exactly is happening?")

    if questions:
        return "Could you please clarify?\n" + "\n".join(questions)

    if fallback:
        return fallback

    return (
        "Could you please clarify?\n"
        "- Where did you notice the issue?\n"
        "- What exactly is happening?"
    )


def _build_confirmation_message(
    location: str,
    problem: str,
    request_type: str,
) -> str:
    """Format a concise summary when a citizen report is understood and dispatched."""
    problem_label = problem.strip().replace("_", " ").capitalize() or "Waste issue"
    req_clean = request_type.strip().replace("_", " ").capitalize() or "Collection"
    request_label = req_clean if req_clean.lower().endswith("request") else f"{req_clean} request"
    return f"Report understood\n{location} → {problem_label} → {request_label}."


def _append_trace(state: CitizenWorkflowState, node_name: str) -> list[str]:
    """Return updated node_trace list without mutating incoming state."""
    return [*state.get("node_trace", []), node_name]


class WorkflowNodes:
    """Thin coordination nodes delegating business logic to existing modules."""

    def __init__(
        self,
        gemini_service: GeminiService,
        validator: CitizenReportValidator,
        tools: WasteWorkflowTools,
    ) -> None:
        """Initialize workflow nodes with independent service/agent components."""
        self.gemini_service = gemini_service
        self.validator = validator
        self.tools = tools

    def extract_node(self, state: CitizenWorkflowState) -> dict[str, Any]:
        """Extract structured citizen report fields using GeminiService."""
        trace = _append_trace(state, "extract")
        raw_message = state.get("raw_message", "")

        if not isinstance(raw_message, str) or not raw_message.strip():
            return {
                "extracted_report": None,
                "extraction_source": None,
                "extraction_error": "Citizen message must not be empty.",
                "error_message": "Citizen message must not be empty.",
                "status": "api_error",
                "node_trace": trace,
            }

        try:
            history = state.get("conversation_history") or []
            user_turns = [
                str(msg.get("content", "")).strip()
                for msg in history
                if msg.get("role") == "user" and str(msg.get("content", "")).strip()
            ]
            if user_turns and raw_message.strip() not in user_turns:
                extraction_input = "\n".join([*user_turns, raw_message.strip()])
            else:
                extraction_input = raw_message

            extraction = self.gemini_service.extract_citizen_report(extraction_input)
            merged_report = _merge_reports(
                state.get("previous_report"), extraction["report"]
            )
            return {
                "extracted_report": merged_report,
                "extraction_source": extraction["source"],
                "extraction_error": None,
                "error_message": None,
                "status": "extracted",
                "node_trace": trace,
            }
        except (GeminiServiceError, Exception) as exc:
            err = f"Gemini extraction failed: {exc}"
            return {
                "extracted_report": None,
                "extraction_source": None,
                "extraction_error": err,
                "error_message": err,
                "status": "api_error",
                "node_trace": trace,
            }

    def validate_node(self, state: CitizenWorkflowState) -> dict[str, Any]:
        """Delegate report validation to CitizenReportValidator."""
        trace = _append_trace(state, "validate")
        extracted = state.get("extracted_report")

        validation_result = self.validator.validate(extracted)
        is_valid = bool(validation_result.get("is_valid", False))
        logger.info(
            "Workflow validated extracted report: is_valid=%s, location=%r, problem=%r, urgency=%r",
            is_valid,
            (extracted or {}).get("location") if isinstance(extracted, dict) else None,
            (extracted or {}).get("problem") if isinstance(extracted, dict) else None,
            (extracted or {}).get("urgency") if isinstance(extracted, dict) else None,
        )

        return {
            "validation_result": validation_result,
            "is_valid": is_valid,
            "clarification_message": validation_result.get("clarification_message"),
            "status": "validated" if is_valid else "needs_clarification",
            "node_trace": trace,
        }

    def collection_request_node(
        self, state: CitizenWorkflowState
    ) -> dict[str, Any]:
        """Execute controlled tools to verify bin and dispatch collection request."""
        trace = _append_trace(state, "create_collection_request")
        tool_calls = list(state.get("tool_calls", []))
        validation_result = state.get("validation_result") or {}
        validated_report = validation_result.get("validated_report") or {}
        req_template = validation_result.get("collection_request") or {}

        location = validated_report.get("location") or req_template.get("location", "")
        problem = validated_report.get("problem", "overflowing_bin")
        urgency = validated_report.get("urgency", "medium")
        priority = req_template.get("priority", urgency.upper())

        try:
            bin_info = self.tools.find_bin_by_location(location)
            tool_calls.append({"tool": "find_bin_by_location", "args": {"location": location}})

            bin_status = self.tools.check_bin_status(bin_info["bin_id"])
            tool_calls.append({"tool": "check_bin_status", "args": {"bin_id": bin_info["bin_id"]}})

            created = self.tools.create_collection_request(
                bin_id=bin_info["bin_id"],
                location=bin_info["location"],
                priority=priority,
                problem=problem,
                urgency=urgency,
                request_id=req_template.get("request_id"),
                waste_weight_kg=bin_status.get("current_waste_kg"),
            )
            logger.info(
                "Workflow used extracted report to create collection_request: bin_id=%s, location=%r, priority=%s",
                bin_info["bin_id"],
                bin_info["location"],
                priority,
            )
            tool_calls.append(
                {
                    "tool": "create_collection_request",
                    "args": {
                        "bin_id": bin_info["bin_id"],
                        "location": bin_info["location"],
                        "priority": priority,
                    },
                }
            )

            confirmation = _build_confirmation_message(
                location=bin_info["location"],
                problem=problem,
                request_type=validated_report.get("request_type", "collection"),
            )

            return {
                "bin_info": bin_info,
                "bin_status": bin_status,
                "collection_request": created["collection_request"],
                "dispatched_message_id": created["message_id"],
                "confirmation_message": confirmation,
                "tool_calls": tool_calls,
                "status": "collection_requested",
                "error_message": None,
                "node_trace": trace,
            }
        except (ToolExecutionError, Exception) as exc:
            err = f"Workflow tool execution failed: {exc}"
            return {
                "collection_request": None,
                "dispatched_message_id": None,
                "tool_calls": tool_calls,
                "status": "tool_error",
                "error_message": err,
                "node_trace": trace,
            }

    def clarification_node(self, state: CitizenWorkflowState) -> dict[str, Any]:
        """Prepare conversational clarification response when validation rejects a report."""
        trace = _append_trace(state, "request_clarification")
        clarification = _build_clarification_message(
            extracted=state.get("extracted_report"),
            validation_result=state.get("validation_result"),
            fallback=state.get("clarification_message"),
        )
        return {
            "clarification_message": clarification,
            "confirmation_message": None,
            "collection_request": None,
            "status": "needs_clarification",
            "node_trace": trace,
        }

    def error_handler_node(self, state: CitizenWorkflowState) -> dict[str, Any]:
        """Safely finalize workflow when Gemini API or tool execution fails."""
        trace = _append_trace(state, "error_handler")
        status = state.get("status", "error")
        if status not in ("api_error", "tool_error"):
            status = "api_error" if state.get("extraction_error") else "tool_error"

        error_msg = (
            state.get("error_message")
            or state.get("extraction_error")
            or "An unexpected workflow error occurred."
        )
        return {
            "is_valid": False,
            "collection_request": None,
            "dispatched_message_id": None,
            "status": status,
            "error_message": error_msg,
            "node_trace": trace,
        }
