"""Pydantic request and response schemas for the Master Box API."""

from __future__ import annotations

import re
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

SAFE_SEGMENT_RE = re.compile(r"^[a-z0-9_]+$")
RIG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_safe_identifier(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not SAFE_SEGMENT_RE.fullmatch(cleaned):
        raise ValueError(f"{field_name} must match ^[a-z0-9_]+$ (got {value!r})")
    return cleaned


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=512)


class UserOut(BaseModel):
    id: str
    username: str
    role: Literal["admin", "operator"]


class LoginResponse(BaseModel):
    access_token: str
    expires_in: int
    user: UserOut


class RefreshResponse(BaseModel):
    access_token: str
    expires_in: int


class CarOut(BaseModel):
    car_id: str
    display_name: str
    base_skins: list[str]
    mapped: bool = True
    has_plates: bool = True


class LookupBrandRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    car_id: str = Field(default="abarth500", max_length=64)

    @field_validator("company_name")
    @classmethod
    def check_company_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("company_name must not be empty")
        return cleaned

    @field_validator("car_id")
    @classmethod
    def check_car_id(cls, v: str) -> str:
        return validate_safe_identifier(v, "car_id")


class CreateLiveryRequest(BaseModel):
    mode: Literal["brand", "custom"] = "brand"
    spec: dict[str, Any]
    art_prompt: Optional[str] = None
    art_kind: Literal["logo", "pattern"] = "pattern"


class LiverySummaryOut(BaseModel):
    id: str
    car_id: str
    skin_folder_name: str
    skin_name: str
    brand_name: str
    zip_sha256: str
    zip_size_bytes: int
    preview_url: str
    spec: dict[str, Any]
    created_by: str
    created_at: str


class CreateRigRequest(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)

    @field_validator("id")
    @classmethod
    def check_rig_id(cls, v: str) -> str:
        cleaned = v.strip()
        if not RIG_ID_RE.fullmatch(cleaned):
            raise ValueError("id must match ^[a-z0-9][a-z0-9_-]{0,63}$")
        return cleaned

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("name must not be empty")
        return cleaned


class CreateDeploymentRequest(BaseModel):
    livery_id: str = Field(min_length=1, max_length=128)
    target: Union[Literal["all"], list[str]] = "all"


class RemoveDeploymentRequest(BaseModel):
    car_id: str = Field(min_length=1, max_length=64)
    skin_folder_name: str = Field(min_length=1, max_length=128)
    target: Union[Literal["all"], list[str]] = "all"

    @field_validator("car_id")
    @classmethod
    def check_car_id(cls, v: str) -> str:
        return validate_safe_identifier(v, "car_id")

    @field_validator("skin_folder_name")
    @classmethod
    def check_skin_folder(cls, v: str) -> str:
        return validate_safe_identifier(v, "skin_folder_name")


class InstalledSkinReport(BaseModel):
    car_id: str = Field(min_length=1, max_length=64)
    skin_folder_name: str = Field(min_length=1, max_length=128)
    zip_sha256: Optional[str] = None

    @field_validator("car_id")
    @classmethod
    def check_car_id(cls, v: str) -> str:
        return validate_safe_identifier(v, "car_id")

    @field_validator("skin_folder_name")
    @classmethod
    def check_skin_folder(cls, v: str) -> str:
        return validate_safe_identifier(v, "skin_folder_name")


class RigHeartbeatRequest(BaseModel):
    ac_cars_dir: Optional[str] = None
    writable_ok: bool = False
    error_message: Optional[str] = None
    installed_skins: Optional[list[InstalledSkinReport]] = None


class JobStatusUpdateRequest(BaseModel):
    status: Literal["downloading", "installed", "removed", "failed"]
    error_message: Optional[str] = None
