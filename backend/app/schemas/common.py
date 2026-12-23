import re
from typing import Annotated, Any, Optional
from pydantic import AfterValidator, BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """NFR-SEC-005: unknown fields are rejected; strings are trimmed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _phone(v: str) -> str:
    clean = re.sub(r"[\s\-().]", "", v)
    if not re.fullmatch(r"(\+[1-9]\d{7,14}|0[1-9]\d{7,8})", clean):
        raise ValueError("Phone must look like 012345678 or +85512345678")
    return clean


Phone = Annotated[str, AfterValidator(_phone)]
Code = Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"), AfterValidator(str.upper)]


def phone_key(v: str) -> str:
    """012 345 678 and +855 12 345 678 are the same number."""
    digits = re.sub(r"\D", "", v)
    if digits.startswith("855"):
        digits = digits[3:]
    return digits.lstrip("0")


class AddressPart(StrictModel):
    house_no: Optional[str] = Field(default=None, max_length=50)
    street: Optional[str] = Field(default=None, max_length=100)
    village: Optional[str] = Field(default=None, max_length=100)
    commune: Optional[str] = Field(default=None, max_length=100)  # commune / sangkat
    district: Optional[str] = Field(default=None, max_length=100)  # district / khan
    province: Optional[str] = Field(default=None, max_length=100)  # province / city


class Address(StrictModel):
    """FR-ORG-007: Cambodian address structure in English and Khmer."""

    en: AddressPart = Field(default_factory=AddressPart)
    km: AddressPart = Field(default_factory=AddressPart)
    postcode: Optional[str] = Field(default=None, max_length=10)


def ok(data: Any, page: int = 1, page_size: int = 50, total: Optional[int] = None) -> dict[str, Any]:
    resp: dict[str, Any] = {"success": True, "data": data}
    if total is not None:
        resp["meta"] = {"page": page, "page_size": page_size, "total": total}
    return resp
