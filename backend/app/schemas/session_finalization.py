from typing import Literal
from uuid import UUID
import math

from pydantic import BaseModel, Field, model_validator


class FinalAssertionItem(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    quantity: int = Field(strict=True, ge=1, le=10000)


class SessionFinalRequest(BaseModel):
    session_id: UUID
    final_event_id: str = Field(max_length=128)
    final_status: Literal["FAST_FINAL", "RECOVERED_FINAL", "REVIEW_REQUIRED"]
    reconcile_status: Literal["RESOLVED", "REVIEW_REQUIRED"]
    cart_version: int = Field(strict=True, ge=0, description="Number of complete committed CONFIRMED interaction groups.")
    last_interaction_sequence: int = Field(strict=True, ge=0, le=10000)
    last_interaction_event_id: str | None = None
    interaction_event_ids: list[str] = Field(max_length=10000)
    final_items: list[FinalAssertionItem] = Field(max_length=100)
    expected_weight_per_shelf: dict[str, float]
    actual_final_weight_per_shelf: dict[str, float]
    suspicious_shelves: list[str] = Field(default_factory=list, max_length=2)
    abnormal_events: list[str] = Field(default_factory=list, max_length=100)
    reasons: list[str] = Field(default_factory=list, max_length=100)
    door_closed_at_unix_ms: float
    lock_confirmed: bool = Field(strict=True)
    trace: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_assertion(self):
        if self.final_event_id != f"{self.session_id}:final":
            raise ValueError("final_event_id must be the stable session final identity")
        if (len(self.interaction_event_ids) != self.last_interaction_sequence
                or len(set(self.interaction_event_ids)) != len(self.interaction_event_ids)
                or self.last_interaction_event_id != (self.interaction_event_ids[-1] if self.interaction_event_ids else None)
                or len({item.sku for item in self.final_items}) != len(self.final_items)):
            raise ValueError("Final stream/cart assertion is inconsistent")
        if (not math.isfinite(self.door_closed_at_unix_ms) or self.door_closed_at_unix_ms <= 0
                or any(not math.isfinite(value) for weights in (self.expected_weight_per_shelf, self.actual_final_weight_per_shelf)
                       for value in weights.values())):
            raise ValueError("Final timestamps/weights must be finite")
        if self.final_status != "REVIEW_REQUIRED" and (
                self.reconcile_status != "RESOLVED" or not self.lock_confirmed or self.abnormal_events or self.reasons
                or self.suspicious_shelves or not self.expected_weight_per_shelf
                or set(self.expected_weight_per_shelf) != set(self.actual_final_weight_per_shelf)):
            raise ValueError("Payable final requires safe/resolved physical evidence")
        return self
