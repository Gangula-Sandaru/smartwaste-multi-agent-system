"""Module 8: Landfill Diversion Agent for waste categorization and routing."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from communication import AgentMessage, MessageBus, MessageType
from models import Waste, WasteType


class WasteCategory(str, Enum):
    """Detailed waste categories managed for landfill diversion."""

    ORGANIC = "organic"
    PLASTIC = "plastic"
    PAPER = "paper"
    METAL = "metal"
    GLASS = "glass"
    OTHER = "other"


class DestinationFacility(str, Enum):
    """Possible waste processing destinations."""

    COMPOSTING = "composting_facility"
    RECYCLING = "recycling_facility"
    LANDFILL = "landfill"


_CATEGORY_ALIASES: dict[str, WasteCategory] = {
    "organic": WasteCategory.ORGANIC,
    "plastic": WasteCategory.PLASTIC,
    "paper": WasteCategory.PAPER,
    "metal": WasteCategory.METAL,
    "glass": WasteCategory.GLASS,
    "other": WasteCategory.OTHER,
    "residual": WasteCategory.OTHER,
    "general": WasteCategory.OTHER,
    "hazardous": WasteCategory.OTHER,
    "recyclable": WasteCategory.PLASTIC,
}


@dataclass
class FacilityPolicy:
    """Acceptance rules and optional capacity limit for a waste facility."""

    facility: DestinationFacility
    accepted_categories: set[WasteCategory]
    is_open: bool = True
    allow_contaminated: bool = False
    max_capacity_kg: float | None = None
    used_capacity_kg: float = 0.0

    @property
    def remaining_capacity_kg(self) -> float | None:
        """Return remaining capacity in kg, or None if unlimited."""
        if self.max_capacity_kg is None:
            return None
        return max(0.0, round(self.max_capacity_kg - self.used_capacity_kg, 4))


@dataclass
class NormalizedWasteBatch:
    """Normalized waste batch ready for diversion rule evaluation."""

    category: WasteCategory
    weight_kg: float
    contaminated: bool = False
    source_bin_id: str | None = None
    is_hazardous: bool = False


def build_default_facility_policies() -> dict[DestinationFacility, FacilityPolicy]:
    """Create default deterministic acceptance policies for all destinations."""
    return {
        DestinationFacility.COMPOSTING: FacilityPolicy(
            facility=DestinationFacility.COMPOSTING,
            accepted_categories={WasteCategory.ORGANIC},
            is_open=True,
            allow_contaminated=False,
        ),
        DestinationFacility.RECYCLING: FacilityPolicy(
            facility=DestinationFacility.RECYCLING,
            accepted_categories={
                WasteCategory.PLASTIC,
                WasteCategory.PAPER,
                WasteCategory.METAL,
                WasteCategory.GLASS,
            },
            is_open=True,
            allow_contaminated=False,
        ),
        DestinationFacility.LANDFILL: FacilityPolicy(
            facility=DestinationFacility.LANDFILL,
            accepted_categories=set(WasteCategory),
            is_open=True,
            allow_contaminated=True,
        ),
    }


class LandfillDiversionAgent:
    """Routes collected waste to composting, recycling, or landfill."""

    def __init__(
        self,
        message_bus: MessageBus | None = None,
        agent_name: str = "LandfillDiversionAgent",
        report_receiver: str = "WasteDashboard",
        facility_policies: dict[DestinationFacility, FacilityPolicy] | None = None,
    ) -> None:
        """Initialize the agent with optional MessageBus and facility policies."""
        if message_bus is not None and not isinstance(message_bus, MessageBus):
            raise TypeError("message_bus must be a MessageBus instance or None.")
        if not isinstance(agent_name, str) or not agent_name.strip():
            raise ValueError("agent_name must be a non-empty string.")
        if not isinstance(report_receiver, str) or not report_receiver.strip():
            raise ValueError("report_receiver must be a non-empty string.")

        self.message_bus = message_bus
        self.agent_name = agent_name.strip()
        self.report_receiver = report_receiver.strip()
        self.policies: dict[DestinationFacility, FacilityPolicy] = (
            facility_policies
            if facility_policies is not None
            else build_default_facility_policies()
        )
        self._cumulative_totals: dict[str, float] = {
            "total_collected_kg": 0.0,
            "recycled_kg": 0.0,
            "composted_kg": 0.0,
            "landfill_kg": 0.0,
        }

    def receive_collected_waste(self) -> list[dict[str, Any] | Waste]:
        """Pull collected waste payloads from MessageBus."""
        if self.message_bus is None:
            return []

        items: list[dict[str, Any] | Waste] = []
        for msg_type in (MessageType.INFORM, MessageType.COMPLETED):
            messages = self.message_bus.receive(
                self.agent_name, message_type=msg_type
            )
            for msg in messages:
                if isinstance(msg.data.get("waste_items"), list):
                    items.extend(msg.data["waste_items"])
                elif any(
                    key in msg.data
                    for key in ("category", "waste_type", "composition", "weight_kg", "collected_kg")
                ):
                    items.append(msg.data)
        return items

    def process_collected_waste(
        self,
        waste_items: list[dict[str, Any] | Waste] | None = None,
        publish_report: bool = True,
    ) -> dict[str, Any]:
        """Categorize waste, apply facility rules, and publish diversion report."""
        combined_items: list[dict[str, Any] | Waste] = []
        if self.message_bus is not None:
            combined_items.extend(self.receive_collected_waste())
        if waste_items is not None:
            combined_items.extend(waste_items)

        batches = self._normalize_items(combined_items)

        category_weights: dict[str, float] = {
            cat.value: 0.0 for cat in WasteCategory
        }
        assignments: list[dict[str, Any]] = []
        rejected_destinations: list[dict[str, Any]] = []

        recycled_kg = 0.0
        composted_kg = 0.0
        landfill_kg = 0.0
        total_collected_kg = 0.0

        for batch in batches:
            category_weights[batch.category.value] = round(
                category_weights[batch.category.value] + batch.weight_kg, 4
            )
            total_collected_kg = round(total_collected_kg + batch.weight_kg, 4)

            batch_allocations = self._route_batch(batch)
            for alloc in batch_allocations:
                assignments.append(alloc)
                dest = alloc["destination"]
                w = alloc["weight_kg"]
                if dest == DestinationFacility.RECYCLING.value:
                    recycled_kg = round(recycled_kg + w, 4)
                elif dest == DestinationFacility.COMPOSTING.value:
                    composted_kg = round(composted_kg + w, 4)
                else:
                    landfill_kg = round(landfill_kg + w, 4)

                if alloc["rejected_by"] is not None:
                    rejected_destinations.append(alloc)

        # Round summary totals to 2 decimal places while preserving exact balance
        total_rounded = round(total_collected_kg, 2)
        recycled_rounded = round(recycled_kg, 2)
        composted_rounded = round(composted_kg, 2)
        landfill_rounded = round(total_rounded - recycled_rounded - composted_rounded, 2)
        if landfill_rounded < 0:
            landfill_rounded = 0.0

        diverted_kg = round(recycled_rounded + composted_rounded, 2)
        diversion_rate_pct = (
            round((diverted_kg / total_rounded) * 100.0, 2)
            if total_rounded > 0
            else 0.0
        )

        self._cumulative_totals["total_collected_kg"] = round(
            self._cumulative_totals["total_collected_kg"] + total_rounded, 2
        )
        self._cumulative_totals["recycled_kg"] = round(
            self._cumulative_totals["recycled_kg"] + recycled_rounded, 2
        )
        self._cumulative_totals["composted_kg"] = round(
            self._cumulative_totals["composted_kg"] + composted_rounded, 2
        )
        self._cumulative_totals["landfill_kg"] = round(
            self._cumulative_totals["landfill_kg"] + landfill_rounded, 2
        )

        report: dict[str, Any] = {
            "total_collected_kg": total_rounded,
            "recycled_kg": recycled_rounded,
            "composted_kg": composted_rounded,
            "landfill_kg": landfill_rounded,
            "diverted_from_landfill_kg": diverted_kg,
            "diversion_rate_pct": diversion_rate_pct,
            "category_weights_kg": {
                k: round(v, 2) for k, v in category_weights.items()
            },
            "assignments": assignments,
            "rejected_destinations": rejected_destinations,
            "report_published": False,
            "message_id": None,
        }

        if publish_report and self.message_bus is not None:
            msg = AgentMessage(
                sender=self.agent_name,
                receiver=self.report_receiver,
                message_type=MessageType.INFORM,
                data=report,
            )
            self.message_bus.publish(msg)
            report["report_published"] = True
            report["message_id"] = msg.message_id

        return report

    def get_cumulative_totals(self) -> dict[str, float]:
        """Return cumulative mass-balanced waste totals across all runs."""
        return dict(self._cumulative_totals)

    def _normalize_items(
        self, items: list[dict[str, Any] | Waste]
    ) -> list[NormalizedWasteBatch]:
        """Convert Waste objects or dicts (including composition splits) into batches."""
        batches: list[NormalizedWasteBatch] = []
        for item in items:
            if isinstance(item, Waste):
                is_haz = item.waste_type == WasteType.HAZARDOUS
                cat = self._resolve_category(item.waste_type.value)
                batches.append(
                    NormalizedWasteBatch(
                        category=cat,
                        weight_kg=float(item.weight_kg),
                        contaminated=is_haz,
                        source_bin_id=item.source_bin_id,
                        is_hazardous=is_haz,
                    )
                )
                continue

            if not isinstance(item, dict):
                raise TypeError(
                    "Each waste item must be a dict or Waste instance."
                )

            source_bin = item.get("source_bin_id") or item.get("bin_id")
            contaminated = bool(item.get("contaminated", False))

            composition = item.get("composition")
            if isinstance(composition, dict) and composition:
                for raw_cat, raw_weight in composition.items():
                    weight = float(raw_weight)
                    if weight <= 0:
                        continue
                    cat = self._resolve_category(str(raw_cat))
                    is_haz = str(raw_cat).strip().lower() == "hazardous"
                    batches.append(
                        NormalizedWasteBatch(
                            category=cat,
                            weight_kg=weight,
                            contaminated=contaminated or is_haz,
                            source_bin_id=str(source_bin) if source_bin else None,
                            is_hazardous=is_haz,
                        )
                    )
                continue

            raw_weight = item.get("weight_kg", item.get("collected_kg", 0.0))
            weight = float(raw_weight)
            if weight <= 0:
                continue

            raw_cat = str(
                item.get("category") or item.get("waste_type") or "other"
            )
            is_haz = raw_cat.strip().lower() == "hazardous"
            cat = self._resolve_category(raw_cat)
            batches.append(
                NormalizedWasteBatch(
                    category=cat,
                    weight_kg=weight,
                    contaminated=contaminated or is_haz,
                    source_bin_id=str(source_bin) if source_bin else None,
                    is_hazardous=is_haz,
                )
            )
        return batches

    @staticmethod
    def _resolve_category(raw_name: str) -> WasteCategory:
        """Map raw category or WasteType strings to a WasteCategory enum."""
        cleaned = raw_name.strip().lower()
        return _CATEGORY_ALIASES.get(cleaned, WasteCategory.OTHER)

    def _route_batch(self, batch: NormalizedWasteBatch) -> list[dict[str, Any]]:
        """Determine destination(s) for a batch while respecting facility rules."""
        preferred = self._preferred_facility(batch.category)

        if preferred == DestinationFacility.LANDFILL:
            reason = (
                "Hazardous or residual waste routed directly to landfill."
                if batch.is_hazardous
                else "Residual/other waste category routed to landfill."
            )
            self._consume_capacity(DestinationFacility.LANDFILL, batch.weight_kg)
            return [
                self._allocation_record(
                    batch=batch,
                    weight_kg=batch.weight_kg,
                    destination=DestinationFacility.LANDFILL,
                    reason=reason,
                    rejected_by=None,
                )
            ]

        policy = self.policies.get(preferred)
        rejection_reason = self._check_rejection(policy, batch)
        if rejection_reason is not None:
            self._consume_capacity(DestinationFacility.LANDFILL, batch.weight_kg)
            return [
                self._allocation_record(
                    batch=batch,
                    weight_kg=batch.weight_kg,
                    destination=DestinationFacility.LANDFILL,
                    reason=(
                        f"Diverted to landfill after rejection by "
                        f"{preferred.value}: {rejection_reason}"
                    ),
                    rejected_by=preferred.value,
                )
            ]

        assert policy is not None
        remaining = policy.remaining_capacity_kg
        if remaining is not None and batch.weight_kg > remaining:
            accepted_weight = round(remaining, 4)
            overflow_weight = round(batch.weight_kg - accepted_weight, 4)
            records: list[dict[str, Any]] = []
            if accepted_weight > 0:
                self._consume_capacity(preferred, accepted_weight)
                records.append(
                    self._allocation_record(
                        batch=batch,
                        weight_kg=accepted_weight,
                        destination=preferred,
                        reason=f"Accepted up to remaining capacity of {preferred.value}.",
                        rejected_by=None,
                    )
                )
            if overflow_weight > 0:
                self._consume_capacity(DestinationFacility.LANDFILL, overflow_weight)
                records.append(
                    self._allocation_record(
                        batch=batch,
                        weight_kg=overflow_weight,
                        destination=DestinationFacility.LANDFILL,
                        reason=(
                            f"Overflow diverted to landfill: {preferred.value} "
                            "reached maximum capacity."
                        ),
                        rejected_by=preferred.value,
                    )
                )
            return records

        self._consume_capacity(preferred, batch.weight_kg)
        return [
            self._allocation_record(
                batch=batch,
                weight_kg=batch.weight_kg,
                destination=preferred,
                reason=f"Accepted by {preferred.value}.",
                rejected_by=None,
            )
        ]

    @staticmethod
    def _preferred_facility(category: WasteCategory) -> DestinationFacility:
        """Select primary target facility for a waste category."""
        if category == WasteCategory.ORGANIC:
            return DestinationFacility.COMPOSTING
        if category in (
            WasteCategory.PLASTIC,
            WasteCategory.PAPER,
            WasteCategory.METAL,
            WasteCategory.GLASS,
        ):
            return DestinationFacility.RECYCLING
        return DestinationFacility.LANDFILL

    @staticmethod
    def _check_rejection(
        policy: FacilityPolicy | None, batch: NormalizedWasteBatch
    ) -> str | None:
        """Return rejection reason if facility cannot accept the batch."""
        if policy is None:
            return "Facility policy is not configured."
        if not policy.is_open:
            return f"{policy.facility.value} is currently closed."
        if batch.is_hazardous:
            return "Hazardous waste is not accepted."
        if batch.contaminated and not policy.allow_contaminated:
            return "Contaminated waste is not accepted."
        if batch.category not in policy.accepted_categories:
            return f"Category '{batch.category.value}' is not accepted."
        if (
            policy.remaining_capacity_kg is not None
            and policy.remaining_capacity_kg <= 0
        ):
            return f"{policy.facility.value} has no remaining capacity."
        return None

    def _consume_capacity(
        self, facility: DestinationFacility, weight_kg: float
    ) -> None:
        """Update used capacity for a destination facility if tracked."""
        policy = self.policies.get(facility)
        if policy is not None:
            policy.used_capacity_kg = round(policy.used_capacity_kg + weight_kg, 4)

    @staticmethod
    def _allocation_record(
        batch: NormalizedWasteBatch,
        weight_kg: float,
        destination: DestinationFacility,
        reason: str,
        rejected_by: str | None,
    ) -> dict[str, Any]:
        """Build a standardized per-batch diversion assignment dictionary."""
        return {
            "category": batch.category.value,
            "weight_kg": round(weight_kg, 2),
            "contaminated": batch.contaminated,
            "source_bin_id": batch.source_bin_id,
            "destination": destination.value,
            "reason": reason,
            "rejected_by": rejected_by,
        }
