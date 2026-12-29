from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.subscriptions.fx import estimate
from apps.subscriptions.models import FXRate, validate_amount


def test_round_after_sum_and_half_up() -> None:
    rates = {
        source: FXRate(source_currency=source, base_currency="RUB", rate=Decimal("0.5025"))
        for source in ("USD", "EUR")
    }
    result = estimate({"EUR": Decimal(1), "USD": Decimal(1)}, "RUB", rates)
    assert result.total == Decimal("1.01")
    assert result.missing == []
    assert len(result.applied) == 2


def test_identity_partial_and_unknown() -> None:
    amounts = {"JPY": Decimal(7), "EUR": Decimal("1.50")}
    result = estimate(amounts, "JPY", {})
    assert result.originals == amounts
    assert result.total == 7
    assert result.missing == ["EUR"]
    assert estimate({"EUR": Decimal(1)}, "JPY", {}).total is None
    assert estimate({}, "RUB", {}).total is None
    assert estimate({"RUB": Decimal("2.50")}, "RUB", {}).total == Decimal("2.50")


def test_yen_rounding_and_amount_validation() -> None:
    rate = FXRate(source_currency="EUR", base_currency="JPY", rate=Decimal("0.5"))
    assert estimate({"EUR": Decimal(5)}, "JPY", {"EUR": rate}).total == 3
    with pytest.raises(ValidationError):
        validate_amount(Decimal("1.01"), "JPY")


@pytest.mark.parametrize("value", ["-1", "0", "NaN", "Infinity"])
def test_invalid_rate(value: str) -> None:
    entry = FXRate(source_currency="EUR", base_currency="RUB", rate=Decimal(value))
    with pytest.raises(ValueError):
        estimate({"EUR": Decimal(1)}, "RUB", {"EUR": entry})


def test_invalid_pair() -> None:
    with pytest.raises(ValueError):
        estimate({"XXX": Decimal(1)}, "RUB", {})
    entry = FXRate(source_currency="EUR", base_currency="JPY", rate=Decimal(1))
    with pytest.raises(ValueError):
        estimate({"EUR": Decimal(1)}, "RUB", {"EUR": entry})


def test_large_product_and_small_rate() -> None:
    rate = FXRate(source_currency="USD", base_currency="EUR", rate=Decimal("9999999999.99999999"))
    amounts = {"USD": Decimal("99999999999999.99")}
    assert estimate(amounts, "EUR", {"USD": rate}).total == Decimal("999999999999999899000000.00")
    rate.rate = Decimal("0.00000001")
    assert estimate({"USD": Decimal("0.01")}, "EUR", {"USD": rate}).total == Decimal("0.00")
