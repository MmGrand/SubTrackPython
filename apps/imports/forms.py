from datetime import date
from typing import Any

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Currency
from apps.subscriptions.forms import SubscriptionForm

from .parser import Mapping


class CandidateSubscriptionForm(SubscriptionForm):
    def clean_anchor_date(self) -> date:
        anchor: date = self.cleaned_data["anchor_date"]
        if anchor < timezone.localdate():
            raise forms.ValidationError(_("Choose today or a later date."))
        return anchor


class UploadForm(forms.Form):
    source_label = forms.CharField(
        label=_("Source label"),
        initial=_("Primary"),
        max_length=64,
        help_text=_("Use a nickname for the bank or account. Never enter an account number."),
    )
    encoding = forms.ChoiceField(
        label=_("Encoding"),
        choices=[("utf-8-sig", "UTF-8 / UTF-8 BOM"), ("cp1251", "Windows-1251")],
    )
    delimiter = forms.ChoiceField(
        label=_("Column separator"),
        choices=[(";", _("Semicolon")), (",", _("Comma")), ("\t", _("Tab"))],
    )
    statement = forms.FileField(
        label=_("Statement (.csv)"), widget=forms.ClearableFileInput(attrs={"accept": ".csv"})
    )
    token = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean_source_label(self) -> str:
        value = str(self.cleaned_data["source_label"])
        if not any(c.isalpha() for c in value) or any(ord(c) < 32 for c in value):
            raise forms.ValidationError(_("Use a short label containing letters."))
        # Use the same source for the default label after a locale switch.
        return "Primary" if value in ("Primary", "Основной") else value

    def clean_statement(self) -> bytes:
        file = self.cleaned_data["statement"]
        try:
            if not file.name.lower().endswith(".csv"):
                raise forms.ValidationError(_("Upload a plain CSV file."))
            return bytes(file.read())
        finally:
            file.close()


class MappingForm(forms.Form):
    date_column = forms.ChoiceField(label=_("Transaction date"))
    date_format = forms.ChoiceField(
        label=_("Date format"),
        choices=[("", "—"), ("iso", _("YYYY-MM-DD")), ("local", _("DD.MM.YYYY"))],
    )
    description = forms.ChoiceField(label=_("Description"))
    amount = forms.ChoiceField(label=_("Amount"))
    decimal = forms.ChoiceField(
        label=_("Decimal separator"), choices=[("", "—"), (".", _("Point")), (",", _("Comma"))]
    )
    currency = forms.ChoiceField(label=_("Currency column"), required=False)
    fixed = forms.ChoiceField(
        label=_("Fixed currency"), choices=[("", "—"), *Currency.choices], required=False
    )
    direction = forms.ChoiceField(
        label=_("Direction"),
        choices=[
            ("", "—"),
            ("negative", _("Negative amounts are debits")),
            ("positive", _("Positive amounts are debits")),
            ("column", _("Separate direction column")),
        ],
    )
    direction_column = forms.ChoiceField(label=_("Direction column"), required=False)
    debit = forms.CharField(label=_("Debit marker"), required=False, max_length=64)
    credit = forms.CharField(label=_("Credit marker"), required=False, max_length=64)
    external_id = forms.ChoiceField(label=_("External ID (optional)"), required=False)

    def __init__(self, names: list[str], *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.columns = [
            "date_column",
            "description",
            "amount",
            "currency",
            "direction_column",
            "external_id",
        ]
        options = [("", "—"), *((str(i), name) for i, name in enumerate(names))]
        for name in self.columns:
            field = self.fields[name]
            assert isinstance(field, forms.ChoiceField)
            field.choices = options

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.errors:
            return data
        columns = [data[name] for name in self.columns if data[name]]
        if len(set(columns)) != len(columns):
            raise forms.ValidationError(_("Use a different column for each field."))
        if bool(data["currency"]) == bool(data["fixed"]):
            raise forms.ValidationError(_("Select either a currency column or one fixed currency."))
        if data["direction"] == "column":
            if (
                not data["direction_column"]
                or not data["debit"]
                or not data["credit"]
                or data["debit"] == data["credit"]
            ):
                raise forms.ValidationError(
                    _("Select the direction column and enter two distinct markers.")
                )
        elif data["direction_column"] or data["debit"] or data["credit"]:
            raise forms.ValidationError(_("Clear direction fields when using signed amounts."))
        for name in self.columns:
            data[name] = int(data[name]) if data[name] else None
        return data

    def mapping(self) -> Mapping:
        return Mapping(**self.cleaned_data)
