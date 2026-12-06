from pydantic import ValidationError as PydanticValidationError
import pytest

from app.schemas.ruc import RucCreateDTO, validate_sunat_ruc


def _make_valid_ruc(prefix10: str) -> str:
    """Helper to compute the official SUNAT modulo-11 check digit for test fixtures."""
    weights = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    remainder = sum(int(prefix10[i]) * weights[i] for i in range(10)) % 11
    diff = 11 - remainder
    digit = 0 if diff == 10 else (1 if diff == 11 else diff)
    return f"{prefix10}{digit}"


def test_real_sample_ruc_20601820111_is_valid() -> None:
    assert validate_sunat_ruc("20601820111") == "20601820111"


@pytest.mark.parametrize(
    "prefix10",
    [
        "1012345678",  # Persona natural
        "1512345678",  # Prefijo 15
        "1712345678",  # Prefijo 17
        "2010004721",  # Persona jurídica
    ],
)
def test_valid_sunat_prefixes_pass_mod11(prefix10: str) -> None:
    valid_ruc = _make_valid_ruc(prefix10)
    assert validate_sunat_ruc(valid_ruc) == valid_ruc


def test_mod11_edge_cases_diff_10_and_diff_11() -> None:
    # Find 10-digit prefixes producing remainder=1 (diff=10 -> 0) and remainder=0 (diff=11 -> 1)
    weights = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    rem1_prefix = next(
        f"20{n:08d}"
        for n in range(100)
        if sum(int(f"20{n:08d}"[i]) * weights[i] for i in range(10)) % 11 == 1
    )
    rem0_prefix = next(
        f"20{n:08d}"
        for n in range(100)
        if sum(int(f"20{n:08d}"[i]) * weights[i] for i in range(10)) % 11 == 0
    )
    assert validate_sunat_ruc(f"{rem1_prefix}0") == f"{rem1_prefix}0"
    assert validate_sunat_ruc(f"{rem0_prefix}1") == f"{rem0_prefix}1"


@pytest.mark.parametrize(
    "invalid_ruc",
    [
        "20601820112",   # Dígito verificador alterado
        "30601820111",   # Prefijo inválido (30)
        "11601820111",   # Prefijo inválido (11)
        "2060182011",    # Longitud corta (10)
        "206018201110",  # Longitud larga (12)
        "2060182011A",   # Alfanumérico
        " 20601820111",  # Espacio inicial
        "",              # Vacío
    ],
)
def test_invalid_rucs_are_rejected(invalid_ruc: str) -> None:
    with pytest.raises(ValueError):
        validate_sunat_ruc(invalid_ruc)


def test_ruc_create_dto_enforces_sunat_mod11() -> None:
    dto = RucCreateDTO(
        ruc="20601820111",
        business_name="  SERVICIOS GENERALES SIHUES E.I.R.L.  ",
        taxpayer_type="E.I.R.L.",
        status="ACTIVO",
        condition="HABIDO",
    )
    assert dto.ruc == "20601820111"
    assert dto.business_name == "SERVICIOS GENERALES SIHUES E.I.R.L."

    with pytest.raises(PydanticValidationError):
        RucCreateDTO(
            ruc="20601820112",
            business_name="EMPRESA INVALIDA S.A.C.",
            taxpayer_type="S.A.C.",
            status="ACTIVO",
            condition="HABIDO",
        )
