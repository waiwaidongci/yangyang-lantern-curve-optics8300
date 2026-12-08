from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.enums import RelabelStatus, Role
from src.errors import Problem
from src.schemas.relabel import EntryPage, MapCreated, MapDetail, MapInput, MapItem, Receipt
from src.security import current_user, require
from src.services import relabel


router = APIRouter(prefix="/relabel-maps", tags=["Relabel mapping"])


@router.post("", response_model=MapCreated, status_code=201)
def create(data: MapInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"relabel:{user['id']}", 12):
        raise Problem(429, "relabel_limited", "Relabel mapping quota reached.")
    return relabel.create(data, user["id"])


@router.get("", response_model=list[MapItem])
def list_maps(
    dataset_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return relabel.list_maps(dataset_id, limit, offset)


@router.get("/{map_id}", response_model=MapDetail)
def detail(map_id: UUID, _user=Depends(current_user)):
    return relabel.detail(map_id)


@router.get("/{map_id}/entries", response_model=EntryPage)
def entries(
    map_id: UUID,
    status: RelabelStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return relabel.entries(map_id, status, limit, offset)


@router.get("/{map_id}/receipts/{old_id}", response_model=Receipt)
def receipt(map_id: UUID, old_id: str, _user=Depends(current_user)):
    return relabel.receipt(map_id, old_id)
