"""Standardized message structure for SmartWaste agents."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid

from communication.message_types import MessageType


@dataclass
class AgentMessage:
    """Represents a message passed between two agents via the MessageBus."""

    sender: str
    receiver: str
    message_type: MessageType
    data: dict[str, Any] = field(default_factory=dict)
    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def __post_init__(self) -> None:
        """Validate message fields to ensure safe communication."""
        if not isinstance(self.sender, str) or not self.sender.strip():
            raise ValueError("sender must be a non-empty string.")
        if not isinstance(self.receiver, str) or not self.receiver.strip():
            raise ValueError("receiver must be a non-empty string.")
        if not isinstance(self.message_type, MessageType):
            raise ValueError(
                f"Invalid message_type: {self.message_type!r}. "
                "Must be a MessageType enum value."
            )
        if not isinstance(self.data, dict):
            raise TypeError("data must be a dictionary.")
        if not isinstance(self.message_id, str) or not self.message_id.strip():
            raise ValueError("message_id must be a non-empty string.")
        if not isinstance(self.timestamp, datetime):
            raise TypeError("timestamp must be a datetime instance.")
