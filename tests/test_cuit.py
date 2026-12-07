"""CUIT check digit: hand-computed cases and the CUIT written by the generator."""

import pytest

from lake import cuit
from lake.generator.model import Coop


def test_check_digit_matches_hand_computation() -> None:
    """Protects the modulo-11 weights; rejects a wrong digit for worked examples."""
    # 2*5 + 0*4 + 1*3 + 2*2 + 3*7 + 4*6 + 5*5 + 6*4 + 7*3 + 8*2 = 148; 148 % 11 = 5; 11 - 5 = 6
    assert cuit.check_digit("2012345678") == 6
    # 3*5 + 0*4 + 8*3 + 8*2 = 55; 55 % 11 = 0; 11 - 0 = 11 -> 0
    assert cuit.check_digit("3088000000") == 0
    # 2*5 + 1*2 = 12; 12 % 11 = 1; 11 - 1 = 10 -> no valid digit for this prefix
    assert cuit.check_digit("2000000001") is None


def test_is_valid_ignores_separators_and_rejects_wrong_digit() -> None:
    """Protects validation of CUIT as people write them; rejects a wrong check digit."""
    assert cuit.is_valid("20-12345678-6")
    assert cuit.is_valid("20 12345678 6")
    assert not cuit.is_valid("20-12345678-7")
    assert not cuit.is_valid("2012345678")  # 10 digits


def test_check_digit_rejects_bad_input() -> None:
    """Protects the input contract; rejects silently computing a digit for non-digits."""
    with pytest.raises(ValueError, match="10 digits"):
        cuit.check_digit("20-1234567")


def test_generated_cuit_valid_unless_planted(coops: list[Coop]) -> None:
    """Protects the answer key: rejects an invalid CUIT that was not planted as an error."""
    planted_codes = {"AUD-06", "cuit_formato_invalido"}
    checked = 0
    for coop in coops:
        for row in coop.asociados:
            planted = row.planted is not None and row.planted.codigo in planted_codes
            assert cuit.is_valid(row.rec.cuit) != planted, (coop.code, row.rec.asociado_id)
            checked += 1
        for period in coop.periods:
            for sale in period.ventas:
                planted = sale.planted is not None and sale.planted.codigo == "AUD-06"
                assert cuit.is_valid(sale.rec.cuit) != planted, (coop.code, sale.rec.numero)
    assert checked > 500


def test_generated_cuit_use_unassigned_document_range(coops: list[Coop]) -> None:
    """Protects ADR-005; rejects a fictitious CUIT outside the 88.000.000-88.999.999 range."""
    for coop in coops:
        for row in coop.asociados:
            assert 88_000_000 <= int(row.rec.cuit[2:10]) <= 88_999_999
