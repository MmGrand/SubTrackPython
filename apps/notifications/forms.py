from typing import Any

from django import forms
from django.utils.translation import gettext_lazy as _


class ReminderForm(forms.Form):
    enabled = forms.BooleanField(required=False, label=_("Show reminders in SubTrack"))
    offsets = forms.TypedMultipleChoiceField(
        label=_("Remind me before the event"),
        choices=[(1, _("1 day")), (3, _("3 days")), (7, _("7 days"))],
        coerce=int,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    email_enabled = forms.BooleanField(required=False, label=_("Also send email reminders"))

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data
        if data.get("enabled") and "offsets" in data and not data["offsets"]:
            self.add_error("offsets", _("Choose at least one reminder interval."))
        if data.get("email_enabled") and not data.get("enabled"):
            self.add_error("email_enabled", _("Turn on reminders in SubTrack first."))
        return data
