from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import DateTime, Index, JSON, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class DeviceTelemetryRaw(UUIDPrimaryKeyMixin, Base):
    """Append-only raw sensor telemetry from Raspberry Pi devices.

    Distinct from device_events (business lifecycle events).
    This table stores raw sensor readings: weight, door state, hardware status, etc.

    Design notes:
    - cabinet_id is a plain UUID column (no FK) so that deleting a cabinet does not
      cascade-delete audit history. Raw telemetry is an append-only audit log.
    - session_id is nullable because telemetry may arrive before or outside a session.
    - received_at_backend is set by the backend when the row is created.
    """

    __tablename__ = "device_telemetry_raw"

    # Device identification — plain UUID, no FK for audit durability
    cabinet_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)

    # Optional session linkage — no FK so telemetry survives session deletion
    session_id: Mapped[Optional[UUID]] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)

    # Sensor classification
    sensor_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        comment="Sensor category: weight, hardware_status, door, lock, system, network",
    )
    shelf_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # Raw reading values
    raw_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)
    normalized_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 4), nullable=True)

    # Full structured payload for audit/replay
    payload_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    # Timestamps
    occurred_at_device: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Timestamp reported by the device itself (may differ from backend time)",
    )
    received_at_backend: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
        comment="Timestamp set by backend when the row is created",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_device_telemetry_raw_cabinet_sensor", "cabinet_id", "sensor_type"),
        Index("ix_device_telemetry_raw_session_sensor", "session_id", "sensor_type"),
    )
