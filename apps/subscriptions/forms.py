from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q, Value
from django.db.models.functions import Lower, Trim
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Currency, User
from apps.subscriptions import selectors
from apps.subscriptions.models import (
    CatalogService,
    Category,
    IntervalUnit,
    Subscription,
    SubscriptionStatus,
    validate_amount,
)

if TYPE_CHECKING:
    CategoryModelForm = forms.ModelForm[Category]
    SubscriptionModelForm = forms.ModelForm[Subscription]
else:
    CategoryModelForm = forms.ModelForm
    SubscriptionModelForm = forms.ModelForm


class CalendarDateField(forms.DateField):
    """Accept the native ISO value and the two masks, always with a full year."""

    input_formats = ("%Y-%m-%d", "%d.%m.%Y", "%m/%d/%Y")

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}), **kwargs
        )


class RateForm(forms.Form):
    base_currency = forms.ChoiceField(choices=Currency.choices, widget=forms.HiddenInput)
    source_currency = forms.ChoiceField(choices=Currency.choices, widget=forms.HiddenInput)
    rate = forms.DecimalField(
        min_value=Decimal("0.00000001"),
        max_digits=18,
        decimal_places=8,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if "base_currency" in data and data["base_currency"] == data.get("source_currency"):
            raise ValidationError(_("Choose two different currencies."))
        return data


class CategoryForm(CategoryModelForm):
    def clean_name(self) -> str:
        name: str = self.cleaned_data["name"]
        others = selectors.categories(self.instance.owner).exclude(pk=self.instance.pk)
        if (
            others.alias(normalized=Lower(Trim("name")))
            .filter(normalized=Lower(Value(name)))
            .exists()
        ):
            raise ValidationError(_("You already have a category with this name."))
        return name

    class Meta:
        model = Category
        fields = ["name", "color"]
        labels = {"name": _("Name"), "color": _("Color")}
        widgets = {"color": forms.TextInput(attrs={"type": "color"})}


def check_category(owner: User, value: str | None) -> None:
    """Keep syntax errors on the form, but return 404 for another owner's UUID."""
    if value:
        try:
            category_id = UUID(value)
        except ValueError:
            return
        selectors.get_category(owner, category_id)


class SubscriptionForm(SubscriptionModelForm):
    amount = forms.DecimalField(
        label=_("Price"),
        max_digits=18,
        decimal_places=4,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    interval_n = forms.IntegerField(label=_("Repeat every"), min_value=1, max_value=365, initial=1)
    effective_date = CalendarDateField(
        label=_("Terms effective from"),
        initial=timezone.localdate,
        help_text=_(
            "Applies to price and schedule changes. Name, category and notes change immediately."
        ),
    )

    class Meta:
        model = Subscription
        field_classes = {"anchor_date": CalendarDateField, "trial_end": CalendarDateField}
        fields = [
            "name",
            "category",
            "catalog_service",
            "amount",
            "currency",
            "interval_n",
            "interval_unit",
            "anchor_date",
            "trial_end",
            "notes",
        ]
        labels = {
            "name": _("Name"),
            "category": _("Category"),
            "catalog_service": _("Catalog service"),
            "currency": _("Currency"),
            "interval_unit": _("Unit"),
            "anchor_date": _("First paid date"),
            "trial_end": _("Trial ends"),
            "notes": _("Notes"),
        }
        help_texts = {
            "trial_end": _("Optional. Must match the first paid date."),
            "catalog_service": _("Optional. Leave blank for a custom service."),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, owner: User, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        categories = selectors.categories(owner)
        services = CatalogService.objects.order_by("name")
        allowed = Q(archived_at__isnull=True)
        active = Q(is_active=True)
        if self.instance._state.adding:
            del self.fields["effective_date"]
            initial = kwargs.get("initial") or {}
            self.initial["currency"] = initial.get("currency", owner.profile.base_currency)
            self.initial["interval_unit"] = initial.get("interval_unit", IntervalUnit.MONTH)
        else:
            allowed |= Q(pk=self.instance.category_id)
            active |= Q(pk=self.instance.catalog_service_id)
            if self.initial.get("effective_date"):
                self.fields["effective_date"].disabled = True
        category = self.fields["category"]
        service = self.fields["catalog_service"]
        assert isinstance(category, forms.ModelChoiceField)
        assert isinstance(service, forms.ModelChoiceField)
        category.queryset = categories.filter(allowed)
        service.queryset = services.filter(active)
        check_category(owner, self.data.get("category"))

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        effective = data.get("effective_date")
        if effective and effective < timezone.localdate():
            self.add_error("effective_date", _("Choose today or a later date."))
        if data.get("trial_end") and data["trial_end"] != data.get("anchor_date"):
            self.add_error("trial_end", _("The trial must end on the first paid date."))
        if "amount" in data and "currency" in data:
            try:
                validate_amount(data["amount"], data["currency"])
            except ValidationError as error:
                self.add_error("amount", error)
        return data


class FilterForm(forms.Form):
    q = forms.CharField(
        label=_("Search"),
        max_length=160,
        required=False,
        widget=forms.TextInput(attrs={"type": "search"}),
    )
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        label=_("Category"),
        empty_label=_("All categories"),
        required=False,
    )
    status = forms.ChoiceField(
        label=_("Status"),
        required=False,
        choices=[
            ("", _("All statuses")),
            *SubscriptionStatus.choices,
            ("archived", _("Archived")),
        ],
    )
    sort = forms.ChoiceField(
        label=_("Sort by"),
        required=False,
        choices=[
            ("", _("Name")),
            ("anchor_date", _("First paid date ↑")),
            ("-anchor_date", _("First paid date ↓")),
            ("amount", _("Price ↑")),
            ("-amount", _("Price ↓")),
        ],
    )

    def __init__(self, owner: User, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        category = self.fields["category"]
        assert isinstance(category, forms.ModelChoiceField)
        category.queryset = selectors.categories(owner)
        check_category(owner, self.data.get("category"))


class ResumeForm(forms.Form):
    anchor_date = CalendarDateField(label=_("New first paid date"))

    def clean_anchor_date(self) -> date:
        anchor: date = self.cleaned_data["anchor_date"]
        if anchor < timezone.localdate():
            raise ValidationError(_("Choose today or a later date."))
        return anchor
