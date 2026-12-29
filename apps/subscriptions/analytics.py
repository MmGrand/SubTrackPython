from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext

from apps.accounts.models import User
from apps.subscriptions import selectors
from apps.subscriptions.fx import Estimate, estimate
from apps.subscriptions.models import (
    Category,
    FXRate,
    IntervalUnit,
    OccurrenceStatus,
    ScheduleTerms,
    Subscription,
    SubscriptionStatus,
)


def monthly_cost(terms: ScheduleTerms) -> Decimal:
    """Keep fractional minor units until currency subtotals have been converted."""
    year = Decimal("365.2425")
    factor, divisor = {
        IntervalUnit.DAY: (year, 12),
        IntervalUnit.WEEK: (year, 84),
        IntervalUnit.MONTH: (Decimal(1), 1),
        IntervalUnit.YEAR: (Decimal(1), 12),
    }[IntervalUnit(terms.interval_unit)]
    assert terms.amount is not None
    return terms.amount * factor / (divisor * terms.interval_n)


def history_start(today: date) -> date:
    if today.month == 12:
        return today.replace(month=1, day=1)
    return date(today.year - 1, today.month + 1, 1)


@dataclass(frozen=True)
class Trial:
    subscription: Subscription
    end: date
    cost: Estimate


@dataclass(frozen=True)
class Report:
    today: date
    start: date
    end: date
    through_30: date
    through_year: date
    paid: Estimate
    months: dict[date, Estimate]
    categories: dict[str, Estimate]
    forecast_30: Estimate
    forecast_year: Estimate
    overdue: Estimate
    monthly: Estimate
    active: int
    trials: list[Trial]
    rates: list[FXRate]

    @property
    def category_rows(self) -> list[tuple[str, Estimate]]:
        # A category called "items" shadows dict.items in Django templates.
        return list(self.categories.items())


def report(
    owner: User, today: date, start: date, end: date, category: Category | None = None
) -> Report:
    """The form's payment dates are inclusive. Forecast windows always start today."""
    base = owner.profile.base_currency
    rates = selectors.exchange_rates(owner)
    used: set[str] = set()

    def convert(amounts: dict[str, Decimal]) -> Estimate:
        used.update(amounts)
        return estimate(dict(amounts), base, rates)

    paid: defaultdict[str, Decimal] = defaultdict(Decimal)
    months: dict[date, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    categories: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for month, name, code, amount in selectors.paid_totals(
        owner, start, end + timedelta(days=1), category
    ):
        paid[code] += amount
        months[month.date()][code] += amount
        categories[name][code] += amount

    next_year = today.replace(
        year=today.year + 1, day=28 if (today.month, today.day) == (2, 29) else today.day
    )
    overdue: dict[str, Decimal] = {}
    short: dict[str, Decimal] = {}
    annual: dict[str, Decimal] = {}
    for code, late, upcoming, forecast in selectors.pending_totals(
        owner, today, next_year, category
    ):
        if late is not None:
            overdue[code] = late
        if upcoming is not None:
            short[code] = upcoming
        if forecast is not None:
            annual[code] = forecast

    items = selectors.subscription_list(
        owner, today, category=category, status=SubscriptionStatus.ACTIVE
    )
    trial_terms: list[tuple[Subscription, date, ScheduleTerms]] = []
    normalized: defaultdict[str, Decimal] = defaultdict(Decimal)
    with localcontext() as context:
        context.prec = 50
        for item in items:
            terms: ScheduleTerms = next(iter(getattr(item, "current_revisions", ())), item)
            if terms.trial_end and terms.trial_end > today:
                trial_terms.append((item, terms.trial_end, terms))
            else:
                normalized[terms.currency] += monthly_cost(terms)
        prices = selectors.trial_prices(
            owner, today, {item.pk: until for item, until, _ in trial_terms}
        )
        trials: list[Trial] = []
        for item, until, current in trial_terms:
            future = prices.get(item.pk, current)
            cost = convert({future.currency: monthly_cost(future)})
            trials.append(Trial(item, until, cost))
    trials.sort(key=lambda trial: trial.end)
    return Report(
        today=today,
        start=start,
        end=end,
        through_30=today + timedelta(days=29),
        through_year=next_year - timedelta(days=1),
        paid=convert(paid),
        months={key: convert(values) for key, values in months.items()},
        categories={key: convert(values) for key, values in categories.items()},
        forecast_30=convert(short),
        forecast_year=convert(annual),
        overdue=convert(overdue),
        monthly=convert(normalized),
        active=len(items),
        trials=trials,
        rates=[rate for code, rate in rates.items() if code in used],
    )


def overview(owner: User, today: date) -> dict[str, object]:
    items = selectors.subscriptions(owner)
    if not items.exists():
        return {"has_subscriptions": False}
    pending = selectors.payment_history(owner, status=OccurrenceStatus.PENDING)
    return {
        "has_subscriptions": True,
        "report": report(owner, today, today.replace(day=1), today),
        "subscriptions": items.filter(archived_at__isnull=True).order_by("name", "pk")[:5],
        "upcoming": pending.filter(due_date__gte=today).order_by("due_date", "pk")[:5],
        "overdue": pending.filter(due_date__lt=today).order_by("due_date", "pk")[:5],
    }
