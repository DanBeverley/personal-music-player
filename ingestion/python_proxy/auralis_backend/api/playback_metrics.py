"""Allowlisted, anonymous browser playback measurements."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PlaybackMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    kind: Literal["selection", "automatic", "resume"]
    event: Literal["attempt", "start", "success", "failure", "cancelled",
                   "stall", "stall_end", "interrupted"]
    duration_ms: int | None = Field(default=None, ge=0, le=3600000)
    sequence: int | None = Field(default=None, ge=1, le=65535)

    android: bool | None = None
    hidden: bool | None = None
    first_hidden_transition: bool | None = None
    staged_ready: bool | None = None
    browser_event: Literal["waiting", "stalled"] | None = None
    ready_state: int | None = Field(default=None, ge=0, le=4)
    buffered_ms: int | None = Field(default=None, ge=0, le=86400000)
    advanced_ms: int | None = Field(default=None, ge=0, le=3600000)

    @model_validator(mode="after")
    def validate_fields(self):
        if (self.duration_ms is not None) != (self.event in {"start", "stall_end"}):
            raise ValueError("duration is required only for start and stall_end")
        if (self.sequence is not None) != (self.event in {"stall", "stall_end"}):
            raise ValueError("sequence is required only for stall and stall_end")
        return self


def record_playback_metric(metric: PlaybackMetric) -> None:
    data = metric.model_dump(exclude_none=True)
    data["received_at"] = datetime.now(timezone.utc).isoformat()
    print("[EBB:playback-metric] " + json.dumps(data, separators=(",", ":")), flush=True)
