"""Controlled, argument-validated Python tools for the LangGraph workflow."""

from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, ValidationError

from communication import AgentMessage, MessageBus, MessageType
from environment import Town


class ToolExecutionError(RuntimeError):
    """Raised when a controlled workflow tool fails validation or execution."""


class CollectionRequestToolArgs(BaseModel):
    """Validated arguments permitted for creating a collection request."""

    bin_id: str = Field(..., min_length=1)
    location: str = Field(..., min_length=1)
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    problem: str = Field(..., min_length=1)
    urgency: Literal["low", "medium", "high"]
    request_id: str | None = None
    waste_weight_kg: float | None = Field(default=None, ge=0.0)


class WasteWorkflowTools:
    """Controlled toolset exposing only permitted read/dispatch actions."""

    def __init__(
        self,
        town: Town,
        message_bus: MessageBus | None = None,
        sender_name: str = "CitizenReportWorkflow",
        fleet_planner_name: str = "DynamicRouteFleetPlanner",
    ) -> None:
        """Bind tools to a Town environment and optional MessageBus."""
        if not isinstance(town, Town):
            raise TypeError("town must be a Town instance.")
        if message_bus is not None and not isinstance(message_bus, MessageBus):
            raise TypeError("message_bus must be a MessageBus instance or None.")

        self.town = town
        self.message_bus = message_bus
        self.sender_name = sender_name
        self.fleet_planner_name = fleet_planner_name

    def find_bin_by_location(self, location: str) -> dict[str, Any]:
        """Find registered bin(s) matching a valid town location."""
        if not isinstance(location, str) or not location.strip():
            raise ToolExecutionError("location must be a non-empty string.")

        clean_loc = location.strip().lower()
        matched = [
            b for b in self.town.get_all_bins() if b.location.lower() == clean_loc
        ]
        if not matched:
            raise ToolExecutionError(
                f"No registered bin found at location '{location}'."
            )

        primary = matched[0]
        return {
            "bin_id": primary.bin_id,
            "location": primary.location,
            "matched_bin_ids": [b.bin_id for b in matched],
        }

    def check_bin_status(self, bin_id: str) -> dict[str, Any]:
        """Return current telemetry/status for a known bin ID."""
        if not isinstance(bin_id, str) or not bin_id.strip():
            raise ToolExecutionError("bin_id must be a non-empty string.")

        try:
            bin_obj = self.town.get_bin(bin_id.strip())
        except KeyError as exc:
            raise ToolExecutionError(str(exc)) from exc

        return {
            "bin_id": bin_obj.bin_id,
            "location": bin_obj.location,
            "waste_type": bin_obj.waste_type.value,
            "current_waste_kg": bin_obj.current_waste_kg,
            "waste_capacity_kg": bin_obj.waste_capacity_kg,
            "fill_percentage": bin_obj.fill_percentage,
            "status": bin_obj.status.value,
        }

    def create_collection_request(
        self,
        bin_id: str,
        location: str,
        priority: str,
        problem: str,
        urgency: str,
        request_id: str | None = None,
        waste_weight_kg: float | None = None,
    ) -> dict[str, Any]:
        """Validate arguments and dispatch a COLLECTION_REQUEST to the bus."""
        try:
            args = CollectionRequestToolArgs(
                bin_id=bin_id,
                location=location,
                priority=priority.strip().upper(),  # type: ignore[arg-type]
                problem=problem.strip().lower(),
                urgency=urgency.strip().lower(),  # type: ignore[arg-type]
                request_id=request_id,
                waste_weight_kg=waste_weight_kg,
            )
        except (ValidationError, AttributeError) as exc:
            raise ToolExecutionError(
                f"Invalid collection request tool arguments: {exc}"
            ) from exc

        try:
            bin_obj = self.town.get_bin(args.bin_id)
        except KeyError as exc:
            raise ToolExecutionError(
                f"Cannot create request for unknown bin '{args.bin_id}'."
            ) from exc

        payload = {
            "request_id": args.request_id or str(uuid.uuid4()),
            "source": "citizen_report_workflow",
            "bin_id": bin_obj.bin_id,
            "location": bin_obj.location,
            "waste_type": bin_obj.waste_type.value,
            "waste_weight_kg": (
                args.waste_weight_kg
                if args.waste_weight_kg is not None
                else bin_obj.current_waste_kg
            ),
            "problem": args.problem,
            "urgency": args.urgency,
            "priority": args.priority,
            "request_type": "collection",
        }

        message_id: str | None = None
        if self.message_bus is not None:
            try:
                msg = AgentMessage(
                    sender=self.sender_name,
                    receiver=self.fleet_planner_name,
                    message_type=MessageType.COLLECTION_REQUEST,
                    data=payload,
                )
                self.message_bus.publish(msg)
                message_id = msg.message_id
            except Exception as exc:
                raise ToolExecutionError(
                    f"Failed to publish collection request: {exc}"
                ) from exc

        return {
            "collection_request": payload,
            "message_id": message_id,
            "dispatched": self.message_bus is not None,
        }
