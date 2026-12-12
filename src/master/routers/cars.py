"""Cars listing route."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import Settings
from ..deps import AuthenticatedUser, get_current_user, get_settings
from ..schemas import CarOut
from ..services import list_supported_cars

router = APIRouter(prefix="/cars", tags=["cars"])


@router.get("", response_model=list[CarOut])
def get_cars(
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> list[CarOut]:
    return [CarOut(**car) for car in list_supported_cars(settings)]
