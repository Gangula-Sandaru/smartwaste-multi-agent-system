"""Typed state definition for the LangGraph citizen reporting workflow."""

from typing import Any, TypedDict


class CitizenWorkflowState(TypedDict, total=False):
    """Shared typed state passed between LangGraph workflow nodes."""

    raw_message: str
    conversation_history: list[dict[str, str]]
    previous_report: dict[str, Any] | None
    extracted_report: dict[str, Any] | None
    extraction_source: str | None
    extraction_error: str | None

    validation_result: dict[str, Any] | None
    is_valid: bool
    clarification_message: str | None
    confirmation_message: str | None

    bin_info: dict[str, Any] | None
    bin_status: dict[str, Any] | None
    collection_request: dict[str, Any] | None
    dispatched_message_id: str | None

    status: str
    error_message: str | None
    tool_calls: list[dict[str, Any]]
    node_trace: list[str]
