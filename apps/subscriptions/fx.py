from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from apps.accounts.models import Currency, Profile, User
from apps.subscriptions.models import FXRate


@transaction.atomic
def save_rate(owner: User, base: str, source: str, rate: Decimal) -> None:
    profile = Profile.objects.select_for_update().get(user=owner)
    if base != profile.base_currency:
        raise ValidationError(_("Your base currency changed. Reload the page and try again."))
    FXRate.objects.update_or_create(
        owner=owner, base_currency=base, source_currency=source, defaults={"rate": rate}
    )


@dataclass(frozen=True)
class Estimate:
    currency: str
    originals: Mapping[str, Decimal]
    total: Decimal | None
    missing: list[str]
    applied: list[FXRate]


def estimate(amounts: Mapping[str, Decimal], base: str, rates: Mapping[str, FXRate]) -> Estimate:
    """Convert currency subtotals once, preserving missing amounts and rate metadata."""
    Currency(base)
    missing: list[str] = []
    applied: list[FXRate] = []
    # Products of two 18-digit decimals and sums across many events can exceed 28 digits.
    with localcontext() as context:
        context.prec = 50
        known = Decimal(0)
        for source, amount in amounts.items():
            Currency(source)
            if source == base:
                known += amount
                continue
            entry = rates.get(source)
            if entry is None:
                missing.append(source)
                continue
            if entry.base_currency != base or entry.source_currency != source:
                raise ValueError("Mismatched exchange rate pair")
            if not isinstance(entry.rate, Decimal) or not entry.rate.is_finite() or entry.rate <= 0:
                raise ValueError("Invalid exchange rate")
            applied.append(entry)
            known += amount * entry.rate
        unit = Decimal("1") if base == Currency.JPY else Decimal("0.01")
        total = (
            known.quantize(unit, rounding=ROUND_HALF_UP) if len(amounts) > len(missing) else None
        )
    return Estimate(base, amounts, total, missing, applied)
