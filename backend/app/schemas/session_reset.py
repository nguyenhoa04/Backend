from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ResetSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=500)
    confirm_session_code: str = Field(min_length=1, max_length=32)


class ResetAckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID
    outcome: Literal["COMPLETED", "RETRYABLE_FAILURE"]
    error: str | None = Field(default=None, max_length=255)
    door_state: Literal["closed", "open", "unknown"] = "unknown"
    lock_state: Literal["locked", "unlocked", "unknown"] = "unknown"
    is_online: bool = False
    observed_at: datetime | None = None
    active_session_id: UUID | None = None
    cleanup_receipt: dict = Field(default_factory=dict)


class HardDeleteSessionRequest(ResetSessionRequest):
    confirm_hard_delete: Literal[True]
