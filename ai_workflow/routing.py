"""Conditional routing functions for the LangGraph citizen workflow."""

from typing import Literal

from ai_workflow.state import CitizenWorkflowState


def route_after_extraction(
    state: CitizenWorkflowState,
) -> Literal["validate", "error_handler"]:
    """Route to error_handler on Gemini API failure, else to validate."""
    if (
        state.get("status") == "api_error"
        or state.get("extraction_error")
        or state.get("extracted_report") is None
    ):
        return "error_handler"
    return "validate"


def route_after_validation(
    state: CitizenWorkflowState,
) -> Literal["create_collection_request", "request_clarification"]:
    """Route valid reports to collection request, invalid to clarification."""
    if state.get("is_valid") is True:
        return "create_collection_request"
    return "request_clarification"


def route_after_collection_request(
    state: CitizenWorkflowState,
) -> Literal["end", "error_handler"]:
    """Route to error_handler if a controlled tool failed, else finish."""
    if state.get("status") == "tool_error" or state.get("error_message"):
        return "error_handler"
    return "end"
