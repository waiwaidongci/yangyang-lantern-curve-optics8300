from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    new_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    old_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    credential: str = Field(min_length=8, max_length=96, pattern=r"^[A-Za-z0-9._:-]+$")


class MapInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_dataset_id: UUID
    relabeled_dataset_id: UUID
    original_run_id: UUID
    entries: list[EntryInput] = Field(min_length=1, max_length=5000)


class MapItem(BaseModel):
    id: UUID
    original_dataset_id: UUID
    relabeled_dataset_id: UUID
    original_run_id: UUID
    created_at: datetime


class MapCreated(MapItem):
    created: bool


class EntryItem(BaseModel):
    new_id: str
    old_id: str | None
    credential: str | None
    status: Literal["carryover", "rejudged", "pending"]
    reason: str
    release: Literal["released_under_original_approval", "withheld"]
    overridden: bool
    old_record: dict[str, Any] | None
    new_record: dict[str, Any] | None


class MapDetail(MapItem):
    policy: dict[str, Any]
    summary: dict[str, int]
    relabeled_run_id: UUID | None


class EntryPage(BaseModel):
    items: list[EntryItem]
    total: int


class Receipt(BaseModel):
    old_id: str
    original_dataset_id: UUID
    original_run_id: UUID
    record: dict[str, Any] | None
    review: dict[str, Any]
    binding: dict[str, Any] | None
