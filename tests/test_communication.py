"""Independent tests for Module 2: Agent Communication System."""

import unittest

from communication import AgentMessage, MessageBus, MessageType


class DummySensorAgent:
    """Minimal dummy sender agent for testing MessageBus communication."""

    def __init__(self, name: str, bus: MessageBus) -> None:
        self.name = name
        self.bus = bus

    def request_collection(self, receiver: str, bin_data: dict) -> AgentMessage:
        """Create and publish a COLLECTION_REQUEST message."""
        msg = AgentMessage(
            sender=self.name,
            receiver=receiver,
            message_type=MessageType.COLLECTION_REQUEST,
            data=bin_data,
        )
        self.bus.publish(msg)
        return msg

    def read_replies(self) -> list[AgentMessage]:
        """Receive all messages addressed to this dummy agent."""
        return self.bus.receive(self.name)


class DummyPlannerAgent:
    """Minimal dummy receiver agent for testing MessageBus communication."""

    def __init__(self, name: str, bus: MessageBus) -> None:
        self.name = name
        self.bus = bus

    def process_requests(self) -> list[AgentMessage]:
        """Receive collection requests and send ACCEPT replies."""
        requests = self.bus.receive(
            self.name, message_type=MessageType.COLLECTION_REQUEST
        )
        for req in requests:
            reply = AgentMessage(
                sender=self.name,
                receiver=req.sender,
                message_type=MessageType.ACCEPT,
                data={
                    "accepted_message_id": req.message_id,
                    "bin_id": req.data["bin_id"],
                },
            )
            self.bus.publish(reply)
        return requests


class TestCommunicationSystem(unittest.TestCase):
    """Verify AgentMessage validation and MessageBus routing/history."""

    def test_two_dummy_agents_exchange_messages(self) -> None:
        """Test message creation, sending, receiving, and history."""
        bus = MessageBus()
        sensor = DummySensorAgent("BinSensorAgent", bus)
        planner = DummyPlannerAgent("DynamicRouteFleetPlanner", bus)

        # 1. Message creation & sending
        sent_msg = sensor.request_collection(
            receiver="DynamicRouteFleetPlanner",
            bin_data={
                "bin_id": "BIN-001",
                "location": "Town Market",
                "fill_level": 90.0,
                "waste_weight": 90.0,
                "priority": "HIGH",
            },
        )
        print(
            f"\n[Sent] {sent_msg.message_type.value} | "
            f"{sent_msg.sender} -> {sent_msg.receiver} | "
            f"ID={sent_msg.message_id} | Data={sent_msg.data}"
        )

        # 2. Message receiving by planner (filtered by COLLECTION_REQUEST)
        received_requests = planner.process_requests()
        self.assertEqual(len(received_requests), 1)
        self.assertEqual(received_requests[0].data["bin_id"], "BIN-001")
        print(f"[Planner Received] {len(received_requests)} request(s)")

        # Inbox for planner should now be empty
        self.assertEqual(bus.receive("DynamicRouteFleetPlanner"), [])

        # 3. Sensor receives ACCEPT reply from planner
        sensor_replies = sensor.read_replies()
        self.assertEqual(len(sensor_replies), 1)
        self.assertEqual(sensor_replies[0].message_type, MessageType.ACCEPT)
        self.assertEqual(
            sensor_replies[0].data["accepted_message_id"], sent_msg.message_id
        )
        print(
            f"[Sensor Received] {sensor_replies[0].message_type.value} | "
            f"Data={sensor_replies[0].data}"
        )

        # 4. Message history and filtering
        all_history = bus.get_history()
        self.assertEqual(len(all_history), 2)

        planner_requests = bus.get_history(
            receiver="DynamicRouteFleetPlanner",
            message_type=MessageType.COLLECTION_REQUEST,
        )
        self.assertEqual(len(planner_requests), 1)

        sensor_accepts = bus.get_history(
            receiver="BinSensorAgent",
            message_type=MessageType.ACCEPT,
        )
        self.assertEqual(len(sensor_accepts), 1)

        print(f"[History] Total messages recorded: {len(all_history)}")

    def test_selective_receive_keeps_other_message_types(self) -> None:
        """Ensure filtering by message_type leaves other types in inbox."""
        bus = MessageBus()
        bus.publish(
            AgentMessage(
                sender="AgentA",
                receiver="AgentB",
                message_type=MessageType.INFORM,
                data={"info": "status ok"},
            )
        )
        bus.publish(
            AgentMessage(
                sender="AgentA",
                receiver="AgentB",
                message_type=MessageType.FAILURE,
                data={"error": "sensor offline"},
            )
        )

        failures = bus.receive("AgentB", message_type=MessageType.FAILURE)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0].data["error"], "sensor offline")

        remaining = bus.receive("AgentB")
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].message_type, MessageType.INFORM)

    def test_invalid_messages_handled_safely(self) -> None:
        """Ensure invalid messages and filters raise clear errors safely."""
        bus = MessageBus()

        with self.assertRaises(TypeError):
            bus.publish({"sender": "A", "receiver": "B"})  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            AgentMessage(
                sender="",
                receiver="Planner",
                message_type=MessageType.INFORM,
            )

        with self.assertRaises(ValueError):
            AgentMessage(
                sender="Sensor",
                receiver="Planner",
                message_type="invalid_type",  # type: ignore[arg-type]
            )

        with self.assertRaises(TypeError):
            AgentMessage(
                sender="Sensor",
                receiver="Planner",
                message_type=MessageType.INFORM,
                data="not-a-dict",  # type: ignore[arg-type]
            )

        self.assertEqual(bus.get_history(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
