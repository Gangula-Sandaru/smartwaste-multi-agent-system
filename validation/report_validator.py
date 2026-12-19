"""Pydantic and business-rule validation for citizen waste reports."""

from collections.abc import Iterable
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from communication import AgentMessage, MessageBus, MessageType
from environment import Town
from models import Bin


_PLACEHOLDER_VALUES = frozenset({"", "unknown", "n/a", "na", "none", "null", "tbd"})


class IssueType(str, Enum):
    """Allowed waste issue categories reported by citizens."""

    OVERFLOWING_BIN = "overflowing_bin"
    DAMAGED_BIN = "damaged_bin"
    ILLEGAL_DUMPING = "illegal_dumping"
    MISSED_COLLECTION = "missed_collection"
    FULL_BIN = "full_bin"


class UrgencyLevel(str, Enum):
    """Allowed urgency levels for citizen reports."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RequestType(str, Enum):
    """Allowed action categories in extracted citizen reports."""

    COLLECTION = "collection"
    MAINTENANCE = "maintenance"
    INSPECTION = "inspection"
    INQUIRY = "inquiry"


_URGENCY_TO_PRIORITY: dict[UrgencyLevel, str] = {
    UrgencyLevel.LOW: "LOW",
    UrgencyLevel.MEDIUM: "MEDIUM",
    UrgencyLevel.HIGH: "HIGH",
}


class CitizenReportInput(BaseModel):
    """Pydantic schema validating structure, types, and allowed values."""

    model_config = ConfigDict(extra="ignore")

    location: str = Field(..., min_length=1)
    problem: IssueType
    urgency: UrgencyLevel
    request_type: RequestType

    @field_validator("location", mode="before")
    @classmethod
    def _validate_location_str(cls, value: Any) -> str:
        """Ensure location is a non-empty string without silently coercing types."""
        if not isinstance(value, str):
            raise ValueError("location must be a string.")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("location must not be empty.")
        return cleaned

    @field_validator("problem", "urgency", "request_type", mode="before")
    @classmethod
    def _normalize_enum_str(cls, value: Any) -> str:
        """Ensure enum fields are non-empty strings and normalize casing."""
        if not isinstance(value, str):
            raise ValueError("Field must be a string.")
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Field must not be empty.")
        return cleaned


class CollectionRequestPayload(BaseModel):
    """Validated collection request payload sent to the fleet planner."""

    request_id: str
    source: str = "citizen_report"
    location: str
    bin_id: str | None = None
    waste_type: str | None = None
    problem: str
    urgency: str
    priority: str
    request_type: str


class CitizenReportValidator:
    """Validates structured citizen reports before system dispatch."""

    def __init__(
        self,
        town: Town,
        message_bus: MessageBus | None = None,
        sender_name: str = "CitizenReportValidator",
        fleet_planner_name: str = "DynamicRouteFleetPlanner",
        supported_request_types: Iterable[str] = (RequestType.COLLECTION.value,),
        collection_areas: Iterable[str] | None = None,
    ) -> None:
        """Initialize the validator with a Town and optional MessageBus."""
        if not isinstance(town, Town):
            raise TypeError("town must be a Town instance.")
        if message_bus is not None and not isinstance(message_bus, MessageBus):
            raise TypeError("message_bus must be a MessageBus instance or None.")
        if not isinstance(sender_name, str) or not sender_name.strip():
            raise ValueError("sender_name must be a non-empty string.")
        if not isinstance(fleet_planner_name, str) or not fleet_planner_name.strip():
            raise ValueError("fleet_planner_name must be a non-empty string.")

        self.town = town
        self.message_bus = message_bus
        self.sender_name = sender_name.strip()
        self.fleet_planner_name = fleet_planner_name.strip()
        self.supported_request_types: set[str] = {
            str(rt).strip().lower() for rt in supported_request_types
        }
        self._extra_collection_areas: set[str] = {
            str(area).strip().lower()
            for area in (collection_areas or ())
            if str(area).strip()
        }
        self._active_reports: set[tuple[str, str, str]] = set()

    def validate(self, report: Any) -> dict[str, Any]:
        """Validate a citizen report, convert if valid, and dispatch to the bus."""
        if not isinstance(report, dict):
            return self._reject(
                errors=[
                    "Invalid report format: expected a dictionary of report fields."
                ],
                clarification=(
                    "The report format is invalid. Please provide a report with "
                    "location, problem, urgency, and request_type."
                ),
            )

        incomplete_fields = self._find_incomplete_fields(report)
        if incomplete_fields:
            fields_text = ", ".join(incomplete_fields)
            return self._reject(
                errors=[f"Missing or incomplete fields: {fields_text}."],
                clarification=(
                    f"Please clarify the missing or unclear information for: "
                    f"{fields_text}."
                ),
            )

        try:
            validated = CitizenReportInput.model_validate(report)
        except ValidationError as exc:
            errors = self._format_pydantic_errors(exc)
            return self._reject(
                errors=errors,
                clarification=(
                    "Some report fields are invalid: "
                    + " ".join(errors)
                    + " Please provide valid values and resubmit."
                ),
            )

        business_errors, canonical_location, matched_bins = (
            self._validate_business_rules(validated)
        )
        if business_errors:
            return self._reject(
                errors=business_errors,
                clarification=" ".join(business_errors),
            )

        assert canonical_location is not None  # Guaranteed when business_errors is empty
        self._sync_completed_reports()

        dedup_key = (
            canonical_location.lower(),
            validated.problem.value,
            validated.request_type.value,
        )
        if dedup_key in self._active_reports:
            dup_msg = (
                f"Duplicate report: an active '{validated.request_type.value}' "
                f"request for '{validated.problem.value}' at '{canonical_location}' "
                "is already in progress."
            )
            return self._reject(
                errors=[dup_msg],
                clarification=dup_msg,
                is_duplicate=True,
            )

        primary_bin = matched_bins[0] if matched_bins else None
        payload = CollectionRequestPayload(
            request_id=str(uuid.uuid4()),
            location=canonical_location,
            bin_id=primary_bin.bin_id if primary_bin else None,
            waste_type=primary_bin.waste_type.value if primary_bin else None,
            problem=validated.problem.value,
            urgency=validated.urgency.value,
            priority=_URGENCY_TO_PRIORITY[validated.urgency],
            request_type=validated.request_type.value,
        )
        collection_request = payload.model_dump()

        message_id: str | None = None
        dispatched = False
        if self.message_bus is not None:
            agent_msg = AgentMessage(
                sender=self.sender_name,
                receiver=self.fleet_planner_name,
                message_type=MessageType.COLLECTION_REQUEST,
                data=collection_request,
            )
            self.message_bus.publish(agent_msg)
            message_id = agent_msg.message_id
            dispatched = True

        self._active_reports.add(dedup_key)

        return {
            "is_valid": True,
            "status": "accepted",
            "clarification_message": None,
            "errors": [],
            "validated_report": {
                "location": canonical_location,
                "problem": validated.problem.value,
                "urgency": validated.urgency.value,
                "request_type": validated.request_type.value,
            },
            "collection_request": collection_request,
            "dispatched": dispatched,
            "message_id": message_id,
            "is_duplicate": False,
        }

    def clear_active_report(
        self, location: str, problem: str, request_type: str = "collection"
    ) -> None:
        """Remove a report from the active duplicate-tracking set."""
        key = (
            location.strip().lower(),
            problem.strip().lower(),
            request_type.strip().lower(),
        )
        self._active_reports.discard(key)

    def reset_duplicates(self) -> None:
        """Clear all tracked active reports."""
        self._active_reports.clear()

    def _find_incomplete_fields(self, report: dict[str, Any]) -> list[str]:
        """Return names of required fields that are missing or placeholder values."""
        required = ("location", "problem", "urgency", "request_type")
        incomplete: list[str] = []
        for field_name in required:
            if field_name not in report or report[field_name] is None:
                incomplete.append(field_name)
                continue
            val = report[field_name]
            if isinstance(val, str) and val.strip().lower() in _PLACEHOLDER_VALUES:
                incomplete.append(field_name)
        return incomplete

    def _validate_business_rules(
        self, validated: CitizenReportInput
    ) -> tuple[list[str], str | None, list[Bin]]:
        """Check town location, bin/collection area match, and request support."""
        errors: list[str] = []

        location_map = {loc.lower(): loc for loc in self.town.get_locations()}
        canonical_location = location_map.get(validated.location.lower())
        matched_bins: list[Bin] = []

        if canonical_location is None:
            known = ", ".join(self.town.get_locations())
            errors.append(
                f"Unknown location '{validated.location}' in town '{self.town.name}'. "
                f"Known locations are: {known}."
            )
        else:
            matched_bins = [
                b for b in self.town.get_all_bins() if b.location == canonical_location
            ]
            is_collection_area = (
                bool(matched_bins)
                or canonical_location.lower() in self._extra_collection_areas
            )
            if not is_collection_area:
                errors.append(
                    f"Location '{canonical_location}' exists in '{self.town.name}', "
                    "but does not match a known bin or collection area."
                )

        if validated.request_type.value not in self.supported_request_types:
            supported = ", ".join(sorted(self.supported_request_types))
            errors.append(
                f"Unsupported request_type '{validated.request_type.value}'. "
                f"Supported request types: {supported}."
            )

        return errors, canonical_location, matched_bins

    def _sync_completed_reports(self) -> None:
        """Clear active report keys when COMPLETED messages arrive on the bus."""
        if self.message_bus is None:
            return
        completed = self.message_bus.receive(
            self.sender_name, message_type=MessageType.COMPLETED
        )
        for msg in completed:
            loc = msg.data.get("location")
            prob = msg.data.get("problem")
            req_type = msg.data.get("request_type", RequestType.COLLECTION.value)
            if isinstance(loc, str) and isinstance(prob, str) and isinstance(req_type, str):
                self.clear_active_report(loc, prob, req_type)

    @staticmethod
    def _format_pydantic_errors(exc: ValidationError) -> list[str]:
        """Convert Pydantic ValidationError items into concise readable messages."""
        messages: list[str] = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in err.get("loc", ())) or "report"
            msg = err.get("msg", "Invalid value")
            messages.append(f"{loc}: {msg}.")
        return messages

    @staticmethod
    def _reject(
        errors: list[str],
        clarification: str,
        is_duplicate: bool = False,
    ) -> dict[str, Any]:
        """Build a standardized safe-rejection dictionary."""
        return {
            "is_valid": False,
            "status": "duplicate" if is_duplicate else "rejected",
            "clarification_message": clarification,
            "errors": errors,
            "validated_report": None,
            "collection_request": None,
            "dispatched": False,
            "message_id": None,
            "is_duplicate": is_duplicate,
        }
