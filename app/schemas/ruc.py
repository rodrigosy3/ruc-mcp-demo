from datetime import date, datetime
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

_RUC_REGEX = re.compile(r"^\d{11}$")
_VALID_RUC_PREFIXES = frozenset({"10", "15", "17", "20"})
_SUNAT_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)


def validate_sunat_ruc(value: str) -> str:
    """Validate Peruvian SUNAT RUC: 11 digits, allowed prefix, and modulo-11 check digit."""
    if not isinstance(value, str) or not _RUC_REGEX.fullmatch(value):
        raise ValueError("El RUC debe contener exactamente 11 dígitos numéricos")

    if value[:2] not in _VALID_RUC_PREFIXES:
        raise ValueError("El RUC debe iniciar con un prefijo válido SUNAT (10, 15, 17 o 20)")

    weighted_sum = sum(int(value[i]) * _SUNAT_WEIGHTS[i] for i in range(10))
    remainder = weighted_sum % 11
    diff = 11 - remainder
    if diff == 10:
        expected_digit = 0
    elif diff == 11:
        expected_digit = 1
    else:
        expected_digit = diff

    if int(value[10]) != expected_digit:
        raise ValueError("Dígito verificador SUNAT (módulo 11) inválido")

    return value


SunatRuc = Annotated[str, AfterValidator(validate_sunat_ruc)]


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("El campo no puede estar vacío")
    return cleaned


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


class RucCreateDTO(BaseModel):
    """Strict input DTO for creating a SUNAT RUC record."""

    ruc: SunatRuc
    business_name: str = Field(min_length=1, max_length=255)
    taxpayer_type: str = Field(min_length=1, max_length=100)
    status: str = Field(min_length=1, max_length=50)
    condition: str = Field(min_length=1, max_length=50)
    trade_name: str | None = Field(default=None, max_length=255)
    start_date: date | None = None
    fiscal_address: str | None = None
    department: str | None = Field(default=None, max_length=100)
    province: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    economic_activity: str | None = None
    source_notes: str | None = None
    extra_data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("business_name", "taxpayer_type", "status", "condition")
    @classmethod
    def validate_required_strings(cls, value: str) -> str:
        return _strip_required(value)

    @field_validator(
        "trade_name",
        "fiscal_address",
        "department",
        "province",
        "district",
        "economic_activity",
        "source_notes",
    )
    @classmethod
    def normalize_optional_strings(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class RucUpdateDTO(BaseModel):
    """Strict partial-update DTO for modifying an existing SUNAT RUC record."""

    business_name: str | None = Field(default=None, min_length=1, max_length=255)
    trade_name: str | None = Field(default=None, max_length=255)
    taxpayer_type: str | None = Field(default=None, min_length=1, max_length=100)
    status: str | None = Field(default=None, min_length=1, max_length=50)
    condition: str | None = Field(default=None, min_length=1, max_length=50)
    start_date: date | None = None
    fiscal_address: str | None = None
    department: str | None = Field(default=None, max_length=100)
    province: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    economic_activity: str | None = None
    source_notes: str | None = None
    extra_data: dict[str, Any] | None = None

    @field_validator("business_name", "taxpayer_type", "status", "condition")
    @classmethod
    def validate_non_empty_when_provided(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required(value)

    @field_validator(
        "trade_name",
        "fiscal_address",
        "department",
        "province",
        "district",
        "economic_activity",
        "source_notes",
    )
    @classmethod
    def normalize_optional_strings(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    def provided_fields(self) -> dict[str, Any]:
        """Return only fields explicitly supplied with non-None values."""
        return {
            key: val
            for key, val in self.model_dump(exclude_unset=True).items()
            if val is not None
        }


class RucSummaryDTO(BaseModel):
    """Compact taxpayer summary DTO for list tables and search results."""

    model_config = ConfigDict(from_attributes=True)

    ruc: str
    business_name: str
    trade_name: str | None = None
    taxpayer_type: str
    status: str
    condition: str
    department: str | None = None
    updated_at: datetime


class RucDetailDTO(BaseModel):
    """Complete taxpayer detail DTO including audit attribution and extra_data."""

    ruc: str
    business_name: str
    trade_name: str | None = None
    taxpayer_type: str
    status: str
    condition: str
    start_date: date | None = None
    fiscal_address: str | None = None
    department: str | None = None
    province: str | None = None
    district: str | None = None
    economic_activity: str | None = None
    source_notes: str | None = None
    extra_data: dict[str, Any] = Field(default_factory=dict)
    created_by_username: str | None = None
    updated_by_username: str | None = None
    created_at: datetime
    updated_at: datetime


class RucStatsDTO(BaseModel):
    """Aggregate KPI counts for RUC dashboard header."""

    total_rucs: int
    active_rucs: int


class RucListResponse(BaseModel):
    """Read-only paginated response for GET /api/v1/rucs."""

    items: list[RucSummaryDTO]
    total: int
    stats: RucStatsDTO
