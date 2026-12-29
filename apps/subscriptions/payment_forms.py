from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django import forms
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.subscriptions import selectors
from apps.subscriptions.forms import CalendarDateField, check_category
from apps.subscriptions.models import (
    BillingOccurrence,
    Category,
    OccurrenceStatus,
    Subscription,
    validate_amount,
)


class PaymentFilters(forms.Form):
    subscription = forms.ModelChoiceField(
        queryset=Subscription.objects.none(),
        label=_("Subscription"),
        empty_label=_("All subscriptions"),
        required=False,
    )
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[("", _("All statuses")), *OccurrenceStatus.choices, ("overdue", _("Overdue"))],
    )

    def __init__(self, owner: User, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        field = self.fields["subscription"]
        assert isinstance(field, forms.ModelChoiceField)
        field.queryset = selectors.payment_subscriptions(owner)

    def clean(self) -> dict[str, Any]:
        super().clean()
        data = self.cleaned_data
        # A malformed filter is a form error. A well-formed UUID outside the account is a 404.
        if "subscription" in self.errors:
            try:
                UUID(self.data["subscription"])
            except ValueError:
                return data
            raise Http404
        return data


class MonthFilters(PaymentFilters):
    month = forms.DateField(
        input_formats=("%Y-%m",),
        widget=forms.HiddenInput,
        required=False,
        error_messages={"invalid": _("Use YYYY-MM for the month.")},
    )

    def clean_month(self) -> date:
        month: date = self.cleaned_data["month"] or timezone.localdate().replace(day=1)
        raw = self.data.get("month")
        if month.year < 2 or (raw and raw != month.isoformat()[:7]):
            raise ValidationError(_("Use YYYY-MM for the month."))
        if month > timezone.localdate() + timedelta(days=366):
            raise ValidationError(_("This month is beyond the schedule."))
        return month


def validate_period(form: forms.Form, data: dict[str, Any]) -> None:
    start, end = data.get("start"), data.get("end")
    if start and end and end < start:
        form.add_error("end", _("Choose an end date on or after the start date."))
    for key in ("start", "end"):
        if data.get(key) and data[key].year in (1, 9999):
            form.add_error(key, _("Choose a year between 2 and 9998."))


class AnalyticsFilters(forms.Form):
    start = CalendarDateField(label=_("Paid from"))
    end = CalendarDateField(label=_("Paid through"))
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        label=_("Category"),
        empty_label=_("All categories"),
        required=False,
    )

    def __init__(self, owner: User, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        category = self.fields["category"]
        assert isinstance(category, forms.ModelChoiceField)
        category.queryset = selectors.categories(owner)
        check_category(owner, self.data.get("category"))

    def clean(self) -> dict[str, Any]:
        super().clean()
        validate_period(self, self.cleaned_data)
        return self.cleaned_data


class HistoryFilters(PaymentFilters):
    start = CalendarDateField(label=_("From"), required=False)
    end = CalendarDateField(label=_("Through"), required=False)
    by = forms.ChoiceField(
        label=_("Filter by"),
        required=False,
        choices=[("", _("Due date")), ("payment", _("Payment date (paid only)"))],
    )

    def clean(self) -> dict[str, Any]:
        super().clean()
        data = self.cleaned_data
        validate_period(self, data)
        if data.get("by") == "payment" and data.get("status") not in ("", "paid"):
            self.add_error("status", _("Payment date applies only to paid events."))
        return data


class PaymentForm(forms.Form):
    amount = forms.DecimalField(
        label=_("Amount paid"),
        max_digits=18,
        decimal_places=4,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    paid_date = CalendarDateField(label=_("Payment date"))
    paid_time = forms.TimeField(
        label=_("Payment time"),
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
        input_formats=("%H:%M",),
    )

    def __init__(self, event: BillingOccurrence, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.currency = event.currency
        now = timezone.localtime()
        self.initial.update(paid_date=now.date(), paid_time=now.time())
        if event.planned_amount is not None:
            step = Decimal(1) if self.currency == "JPY" else Decimal("0.01")
            self.initial["amount"] = event.planned_amount.quantize(step)
        self.fields["paid_time"].help_text = timezone.get_current_timezone_name()

    def clean(self) -> dict[str, Any]:
        super().clean()
        data = self.cleaned_data
        if "amount" in data:
            try:
                validate_amount(data["amount"], self.currency)
            except ValidationError as error:
                self.add_error("amount", error)
        if "paid_date" in data and "paid_time" in data:
            local = datetime.combine(data["paid_date"], data["paid_time"])
            if local.year in (1, 9999):
                self.add_error("paid_date", _("Choose a year between 2 and 9998."))
            else:
                try:
                    # Django rejects ambiguous and nonexistent wall times in the active zone.
                    data["paid_at"] = forms.DateTimeField().clean(local)
                except ValidationError:
                    self.add_error("paid_time", _("Choose an unambiguous local time that exists."))
        return data
