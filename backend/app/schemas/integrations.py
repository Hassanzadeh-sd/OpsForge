"""Data models for the collaboration notification endpoints."""

from pydantic import BaseModel


class CollaborationNotificationRequest(BaseModel):
    channel: str
    message: str = "OpsForge Channel connectivity test: the configuration is valid and can receive alert, diagnosis and approval notifications."
