"""Message bus for decoupled publish/receive communication between agents."""

from collections import defaultdict

from communication.message import AgentMessage
from communication.message_types import MessageType


class MessageBus:
    """In-memory message broker with per-agent inboxes and message history."""

    def __init__(self) -> None:
        """Initialize empty agent inboxes and message history."""
        self._inboxes: dict[str, list[AgentMessage]] = defaultdict(list)
        self._history: list[AgentMessage] = []

    def publish(self, message: AgentMessage) -> None:
        """Publish a validated AgentMessage to the receiver's inbox and history."""
        if not isinstance(message, AgentMessage):
            raise TypeError(
                "Invalid message: expected an AgentMessage instance."
            )

        self._inboxes[message.receiver].append(message)
        self._history.append(message)

    def receive(
        self,
        receiver: str,
        message_type: MessageType | None = None,
    ) -> list[AgentMessage]:
        """Retrieve and remove messages for a receiver, optionally filtered by type."""
        if not isinstance(receiver, str) or not receiver.strip():
            raise ValueError("receiver must be a non-empty string.")
        if message_type is not None and not isinstance(message_type, MessageType):
            raise ValueError("message_type filter must be a MessageType enum.")

        inbox = self._inboxes.get(receiver, [])
        if not inbox:
            return []

        if message_type is None:
            messages = list(inbox)
            self._inboxes[receiver].clear()
            return messages

        matched: list[AgentMessage] = []
        remaining: list[AgentMessage] = []
        for msg in inbox:
            if msg.message_type == message_type:
                matched.append(msg)
            else:
                remaining.append(msg)

        self._inboxes[receiver] = remaining
        return matched

    def get_history(
        self,
        receiver: str | None = None,
        message_type: MessageType | None = None,
    ) -> list[AgentMessage]:
        """Return published message history, optionally filtered by receiver and type."""
        if receiver is not None and (
            not isinstance(receiver, str) or not receiver.strip()
        ):
            raise ValueError("receiver filter must be a non-empty string.")
        if message_type is not None and not isinstance(message_type, MessageType):
            raise ValueError("message_type filter must be a MessageType enum.")

        results = self._history
        if receiver is not None:
            results = [msg for msg in results if msg.receiver == receiver]
        if message_type is not None:
            results = [msg for msg in results if msg.message_type == message_type]
        return list(results)
