"""Message type definitions for inter-agent communication."""

from enum import Enum


class MessageType(str, Enum):
    """Standardized message types exchanged between SmartWaste agents."""

    INFORM = "inform"
    COLLECTION_REQUEST = "collection_request"
    PROPOSE = "propose"
    ACCEPT = "accept"
    REJECT = "reject"
    COMPLETED = "completed"
    FAILURE = "failure"
