"""Independent tests for Module 3: Bin Sensor Telemetry Agent."""

import unittest

from agents.bin_sensor_agent import (
    BinSensorAgent,
    SensorConfig,
    create_sample_sensor_readings,
)
from communication import AgentMessage, MessageBus, MessageType
from environment import create_sample_town


class TestBinSensorAgent(unittest.TestCase):
    """Verify BinSensorAgent perceive-reason-act cycle and edge cases."""

    def setUp(self) -> None:
        """Create a fresh Town, MessageBus, and BinSensorAgent for each test."""
        self.town = create_sample_town()
        self.bus = MessageBus()
        self.agent = BinSensorAgent(
            town=self.town,
            message_bus=self.bus,
            config=SensorConfig(),
        )

    def test_bin_at_95_percent_triggers_critical_request(self) -> None:
        """A bin at 95% fill should send a CRITICAL COLLECTION_REQUEST."""
        readings = {
            "BIN-001": 95.0,  # 95% of 100 kg
            "BIN-002": 10.0,
            "BIN-003": 10.0,
            "BIN-004": 10.0,
            "BIN-005": 10.0,
        }
        result = self.agent.run_cycle(readings)
        requests = result["requests_sent"]

        self.assertEqual(len(requests), 1)
        req = requests[0]
        self.assertEqual(req.message_type, MessageType.COLLECTION_REQUEST)
        self.assertEqual(req.receiver, "DynamicRouteFleetPlanner")
        self.assertEqual(req.data["bin_id"], "BIN-001")
        self.assertEqual(req.data["fill_percentage"], 95.0)
        self.assertEqual(req.data["priority"], "CRITICAL")

        planner_inbox = self.bus.receive(
            "DynamicRouteFleetPlanner", MessageType.COLLECTION_REQUEST
        )
        self.assertEqual(len(planner_inbox), 1)

    def test_bin_at_40_percent_does_not_request_collection(self) -> None:
        """A bin at 40% fill is NORMAL and should not trigger a request."""
        readings = {
            "BIN-001": 20.0,  # 20%
            "BIN-002": 20.0,  # 25%
            "BIN-003": 30.0,  # 25%
            "BIN-004": 60.0,  # 40% of 150 kg
            "BIN-005": 30.0,  # 30%
        }
        result = self.agent.run_cycle(readings)

        self.assertEqual(len(result["requests_sent"]), 0)
        self.assertEqual(len(result["abnormal_alerts"]), 0)
        bin_004_state = next(
            s for s in result["states"] if s.bin_id == "BIN-004"
        )
        self.assertEqual(bin_004_state.fill_percentage, 40.0)
        self.assertEqual(bin_004_state.priority, "NORMAL")
        self.assertFalse(bin_004_state.needs_collection)

    def test_abnormal_sensor_readings_detected_and_reported(self) -> None:
        """Negative, over-capacity, and missing readings must trigger FAILURE."""
        readings = {
            "BIN-001": -5.0,    # Negative reading
            "BIN-002": 150.0,   # Exceeds 80 kg capacity
            # BIN-003 missing   -> Missing sensor data
            "BIN-004": 30.0,    # 20% -> NORMAL
            "BIN-005": 20.0,    # 20% -> NORMAL
        }
        result = self.agent.run_cycle(readings)

        self.assertEqual(len(result["requests_sent"]), 0)
        self.assertEqual(len(result["abnormal_alerts"]), 3)

        alerted_bins = {msg.data["bin_id"] for msg in result["abnormal_alerts"]}
        self.assertEqual(alerted_bins, {"BIN-001", "BIN-002", "BIN-003"})

        planner_failures = self.bus.receive(
            "DynamicRouteFleetPlanner", MessageType.FAILURE
        )
        self.assertEqual(len(planner_failures), 3)

    def test_duplicate_request_prevention_and_reset(self) -> None:
        """Same bin must not get duplicate requests until marked collected."""
        readings = {
            "BIN-001": 95.0,
            "BIN-002": 10.0,
            "BIN-003": 10.0,
            "BIN-004": 10.0,
            "BIN-005": 10.0,
        }

        first_cycle = self.agent.run_cycle(readings)
        self.assertEqual(len(first_cycle["requests_sent"]), 1)

        second_cycle = self.agent.run_cycle(readings)
        self.assertEqual(len(second_cycle["requests_sent"]), 0)
        self.assertEqual(second_cycle["skipped_duplicates"], ["BIN-001"])

        # Simulate planner/collection completion message clearing active state
        self.bus.publish(
            AgentMessage(
                sender="DynamicRouteFleetPlanner",
                receiver="BinSensorAgent",
                message_type=MessageType.COMPLETED,
                data={"bin_id": "BIN-001"},
            )
        )

        third_cycle = self.agent.run_cycle(readings)
        self.assertEqual(len(third_cycle["requests_sent"]), 1)

    def test_sample_five_bin_simulation(self) -> None:
        """Run the sample 5-bin reading scenario and verify priorities."""
        readings = create_sample_sensor_readings()
        result = self.agent.run_cycle(readings)

        # BIN-001 (95% CRITICAL), BIN-002 (80% HIGH), BIN-003 (55% MEDIUM)
        self.assertEqual(len(result["requests_sent"]), 3)
        # BIN-005 (-12.0 kg) is abnormal
        self.assertEqual(len(result["abnormal_alerts"]), 1)
        self.assertEqual(
            result["abnormal_alerts"][0].data["bin_id"], "BIN-005"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
