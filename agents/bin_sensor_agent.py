"""Bin Sensor Telemetry Agent for monitoring garbage-bin fill levels."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from communication import AgentMessage, MessageBus, MessageType
from environment import Town
from models import Bin, BinStatus


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "settings.json"


@dataclass
class SensorConfig:
    """Configurable thresholds and agent names for bin telemetry monitoring."""

    agent_name: str = "BinSensorAgent"
    fleet_planner_name: str = "DynamicRouteFleetPlanner"
    medium_min_pct: float = 50.0
    high_min_pct: float = 75.0
    critical_min_pct: float = 90.0

    def __post_init__(self) -> None:
        """Validate that thresholds are ordered and within 0 to 100."""
        if not (
            0.0
            <= self.medium_min_pct
            < self.high_min_pct
            < self.critical_min_pct
            <= 100.0
        ):
            raise ValueError(
                "Thresholds must satisfy: "
                "0 <= medium_min_pct < high_min_pct < critical_min_pct <= 100."
            )

    @classmethod
    def from_json_file(cls, path: Path = DEFAULT_CONFIG_PATH) -> "SensorConfig":
        """Load SensorConfig from a JSON configuration file."""
        with path.open("r", encoding="utf-8") as file:
            raw = json.load(file)

        section = raw.get("bin_sensor", {})
        thresholds = section.get("thresholds", {})
        return cls(
            agent_name=section.get("agent_name", cls.agent_name),
            fleet_planner_name=section.get(
                "fleet_planner_name", cls.fleet_planner_name
            ),
            medium_min_pct=float(
                thresholds.get("medium_min_pct", cls.medium_min_pct)
            ),
            high_min_pct=float(thresholds.get("high_min_pct", cls.high_min_pct)),
            critical_min_pct=float(
                thresholds.get("critical_min_pct", cls.critical_min_pct)
            ),
        )


@dataclass
class PerceivedReading:
    """Raw sensor observation paired with its Town bin metadata."""

    bin_obj: Bin
    reading_kg: Any


@dataclass
class ReasonedBinState:
    """Evaluation result for a single bin after applying telemetry rules."""

    bin_id: str
    location: str
    waste_type: str
    fill_percentage: float | None
    waste_weight_kg: float | None
    priority: str
    needs_collection: bool
    is_abnormal: bool
    reason: str


class BinSensorAgent:
    """Monitors bin sensor readings and publishes collection requests."""

    def __init__(
        self,
        town: Town,
        message_bus: MessageBus,
        config: SensorConfig | None = None,
    ) -> None:
        """Initialize the agent with a Town, MessageBus, and SensorConfig."""
        self.town = town
        self.message_bus = message_bus
        if config is not None:
            self.config = config
        elif DEFAULT_CONFIG_PATH.exists():
            self.config = SensorConfig.from_json_file(DEFAULT_CONFIG_PATH)
        else:
            self.config = SensorConfig()

        self._active_requests: set[str] = set()

    def perceive(
        self, sensor_readings: dict[str, Any]
    ) -> list[PerceivedReading]:
        """PERCEIVE: Read bins from Town and pair them with sensor readings."""
        if not isinstance(sensor_readings, dict):
            raise TypeError("sensor_readings must be a dictionary.")

        perceived: list[PerceivedReading] = []
        for bin_obj in self.town.get_all_bins():
            reading = sensor_readings.get(bin_obj.bin_id, None)
            perceived.append(
                PerceivedReading(bin_obj=bin_obj, reading_kg=reading)
            )
        return perceived

    def reason(
        self, perceived_readings: list[PerceivedReading]
    ) -> list[ReasonedBinState]:
        """REASON: Validate readings, calculate fill %, and assign priority."""
        results: list[ReasonedBinState] = []

        for item in perceived_readings:
            bin_obj = item.bin_obj
            reading = item.reading_kg

            abnormal_reason = self._check_abnormal_reading(bin_obj, reading)
            if abnormal_reason is not None:
                results.append(
                    ReasonedBinState(
                        bin_id=bin_obj.bin_id,
                        location=bin_obj.location,
                        waste_type=bin_obj.waste_type.value,
                        fill_percentage=None,
                        waste_weight_kg=None,
                        priority="ABNORMAL",
                        needs_collection=False,
                        is_abnormal=True,
                        reason=abnormal_reason,
                    )
                )
                continue

            weight_kg = float(reading)
            bin_obj.current_waste_kg = weight_kg
            fill_pct = bin_obj.fill_percentage
            priority, needs_collection = self._classify_priority(fill_pct)

            if fill_pct >= self.config.critical_min_pct:
                bin_obj.status = BinStatus.FULL
            elif needs_collection:
                bin_obj.status = BinStatus.NEEDS_COLLECTION
            else:
                bin_obj.status = BinStatus.NORMAL

            results.append(
                ReasonedBinState(
                    bin_id=bin_obj.bin_id,
                    location=bin_obj.location,
                    waste_type=bin_obj.waste_type.value,
                    fill_percentage=fill_pct,
                    waste_weight_kg=weight_kg,
                    priority=priority,
                    needs_collection=needs_collection,
                    is_abnormal=False,
                    reason="OK",
                )
            )

        return results

    def act(self, reasoned_states: list[ReasonedBinState]) -> dict[str, Any]:
        """ACT: Publish collection requests and abnormal-reading alerts."""
        self._sync_completed_requests()

        sent_requests: list[AgentMessage] = []
        skipped_duplicates: list[str] = []
        abnormal_alerts: list[AgentMessage] = []

        for state in reasoned_states:
            if state.is_abnormal:
                alert = AgentMessage(
                    sender=self.config.agent_name,
                    receiver=self.config.fleet_planner_name,
                    message_type=MessageType.FAILURE,
                    data={
                        "bin_id": state.bin_id,
                        "location": state.location,
                        "reason": state.reason,
                    },
                )
                self.message_bus.publish(alert)
                abnormal_alerts.append(alert)
                continue

            if not state.needs_collection:
                continue

            if state.bin_id in self._active_requests:
                skipped_duplicates.append(state.bin_id)
                continue

            request = AgentMessage(
                sender=self.config.agent_name,
                receiver=self.config.fleet_planner_name,
                message_type=MessageType.COLLECTION_REQUEST,
                data={
                    "bin_id": state.bin_id,
                    "location": state.location,
                    "waste_type": state.waste_type,
                    "fill_percentage": state.fill_percentage,
                    "waste_weight_kg": state.waste_weight_kg,
                    "priority": state.priority,
                },
            )
            self.message_bus.publish(request)
            self._active_requests.add(state.bin_id)
            sent_requests.append(request)

        return {
            "requests_sent": sent_requests,
            "skipped_duplicates": skipped_duplicates,
            "abnormal_alerts": abnormal_alerts,
            "states": reasoned_states,
        }

    def run_cycle(self, sensor_readings: dict[str, Any]) -> dict[str, Any]:
        """Execute one full perceive -> reason -> act telemetry cycle."""
        perceived = self.perceive(sensor_readings)
        reasoned = self.reason(perceived)
        return self.act(reasoned)

    def mark_bin_collected(self, bin_id: str) -> None:
        """Clear an active collection request once a bin has been emptied."""
        self._active_requests.discard(bin_id)

    def get_active_requests(self) -> set[str]:
        """Return bin IDs that currently have an active collection request."""
        return set(self._active_requests)

    def _sync_completed_requests(self) -> None:
        """Clear active requests if COMPLETED messages were sent to this agent."""
        completed = self.message_bus.receive(
            self.config.agent_name, message_type=MessageType.COMPLETED
        )
        for msg in completed:
            bin_id = msg.data.get("bin_id")
            if isinstance(bin_id, str):
                self._active_requests.discard(bin_id)

    def _check_abnormal_reading(
        self, bin_obj: Bin, reading: Any
    ) -> str | None:
        """Return an error description if the sensor reading is invalid."""
        if reading is None:
            return "Missing sensor data."
        if isinstance(reading, bool) or not isinstance(reading, (int, float)):
            return f"Invalid non-numeric sensor reading: {reading!r}."
        if reading < 0:
            return f"Negative sensor reading ({reading} kg)."
        if reading > bin_obj.waste_capacity_kg:
            return (
                f"Reading ({reading} kg) exceeds bin capacity "
                f"({bin_obj.waste_capacity_kg} kg)."
            )
        return None

    def _classify_priority(self, fill_percentage: float) -> tuple[str, bool]:
        """Map fill percentage to (priority_label, needs_collection)."""
        if fill_percentage >= self.config.critical_min_pct:
            return "CRITICAL", True
        if fill_percentage >= self.config.high_min_pct:
            return "HIGH", True
        if fill_percentage >= self.config.medium_min_pct:
            return "MEDIUM", True
        return "NORMAL", False


def create_sample_sensor_readings() -> dict[str, Any]:
    """Return simulated sensor readings for five bins, including an abnormal one."""
    return {
        "BIN-001": 95.0,   # 95% of 100 kg -> CRITICAL
        "BIN-002": 64.0,   # 80% of 80 kg  -> HIGH
        "BIN-003": 66.0,   # 55% of 120 kg -> MEDIUM
        "BIN-004": 60.0,   # 40% of 150 kg -> NORMAL (no collection)
        "BIN-005": -12.0,  # Abnormal negative reading
    }
