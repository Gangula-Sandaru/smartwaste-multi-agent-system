"""LangGraph graph assembly and runner for AI-assisted citizen reporting."""

from typing import Any

from langgraph.graph import END, START, StateGraph

from ai_workflow.nodes import WorkflowNodes
from ai_workflow.routing import (
    route_after_collection_request,
    route_after_extraction,
    route_after_validation,
)
from ai_workflow.state import CitizenWorkflowState
from ai_workflow.tools import WasteWorkflowTools
from communication import MessageBus
from environment import Town
from services.gemini_service import GeminiService
from validation.report_validator import CitizenReportValidator


def build_citizen_report_graph(
    town: Town,
    gemini_service: GeminiService | None = None,
    validator: CitizenReportValidator | None = None,
    tools: WasteWorkflowTools | None = None,
    message_bus: MessageBus | None = None,
) -> Any:
    """Build and compile the LangGraph StateGraph for citizen reporting."""
    gemini = gemini_service or GeminiService()
    # Keep validator decoupled from bus dispatch so collection_request_node
    # controls permitted tool execution and dispatch.
    report_validator = validator or CitizenReportValidator(
        town=town,
        message_bus=None,
    )
    workflow_tools = tools or WasteWorkflowTools(
        town=town,
        message_bus=message_bus,
    )

    nodes = WorkflowNodes(
        gemini_service=gemini,
        validator=report_validator,
        tools=workflow_tools,
    )

    graph = StateGraph(CitizenWorkflowState)
    graph.add_node("extract", nodes.extract_node)
    graph.add_node("validate", nodes.validate_node)
    graph.add_node("create_collection_request", nodes.collection_request_node)
    graph.add_node("request_clarification", nodes.clarification_node)
    graph.add_node("error_handler", nodes.error_handler_node)

    graph.add_edge(START, "extract")
    graph.add_conditional_edges(
        "extract",
        route_after_extraction,
        {
            "validate": "validate",
            "error_handler": "error_handler",
        },
    )
    graph.add_conditional_edges(
        "validate",
        route_after_validation,
        {
            "create_collection_request": "create_collection_request",
            "request_clarification": "request_clarification",
        },
    )
    graph.add_conditional_edges(
        "create_collection_request",
        route_after_collection_request,
        {
            "end": END,
            "error_handler": "error_handler",
        },
    )
    graph.add_edge("request_clarification", END)
    graph.add_edge("error_handler", END)

    return graph.compile()


class CitizenReportWorkflow:
    """High-level coordinator wrapping the compiled LangGraph workflow."""

    def __init__(
        self,
        town: Town,
        gemini_service: GeminiService | None = None,
        validator: CitizenReportValidator | None = None,
        tools: WasteWorkflowTools | None = None,
        message_bus: MessageBus | None = None,
    ) -> None:
        """Initialize and compile the citizen reporting LangGraph workflow."""
        self.town = town
        self.message_bus = message_bus
        self.graph = build_citizen_report_graph(
            town=town,
            gemini_service=gemini_service,
            validator=validator,
            tools=tools,
            message_bus=message_bus,
        )

    def run(
        self,
        message: str,
        previous_report: dict[str, Any] | None = None,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> CitizenWorkflowState:
        """Execute the workflow for a citizen complaint and return final state."""
        initial_state: CitizenWorkflowState = {
            "raw_message": message,
            "previous_report": previous_report,
            "conversation_history": list(conversation_history or []),
            "tool_calls": [],
            "node_trace": [],
        }
        return self.graph.invoke(initial_state)
