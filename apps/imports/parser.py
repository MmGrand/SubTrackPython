import csv
import hashlib
import io
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.accounts.models import Currency
from apps.subscriptions.models import validate_amount

from .models import Direction, PreviewRow
from .upload import MAX_BYTES

MAX_ROWS = 20_000
ERRORS = {
    "width": gettext_lazy("Unexpected number of columns."),
    "date": gettext_lazy("Invalid or future date."),
    "description": gettext_lazy("Description must contain 1–256 characters."),
    "currency": gettext_lazy("Unsupported currency."),
    "amount": gettext_lazy("Check the amount, decimal separator and currency precision."),
    "direction": gettext_lazy("Unknown direction or negative amount in column mode."),
    "id": gettext_lazy("External ID exceeds 256 characters."),
}


def digest(*values: object) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def records(content: bytes, encoding: str, delimiter: str) -> Iterator[tuple[int, list[str]]]:
    if len(content) > MAX_BYTES:
        raise ValidationError(_("Choose a CSV file up to 5 MiB."))
    signatures = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\xd0\xcf\x11\xe0")
    if content.startswith(signatures) or b"\0" in content:
        raise ValidationError(_("Upload a plain CSV file."))
    try:
        stream = io.StringIO(content.decode(encoding), newline="")
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        for index, row in enumerate(reader):
            if index > MAX_ROWS:
                raise ValidationError(_("The file exceeds 20,000 data rows."))
            yield reader.line_num, row
    except UnicodeError, csv.Error:
        raise ValidationError(_("Check the encoding, delimiter and CSV quoting.")) from None


def headers(content: bytes, encoding: str, delimiter: str) -> list[str]:
    titles = next(records(content, encoding, delimiter), (0, []))[1]
    names = [s.strip() for s in titles]
    if (
        len(names) < 3
        or len(set(s.casefold() for s in names)) != len(names)
        or any(not s or len(s) > 256 for s in names)
    ):
        raise ValidationError(
            _("Choose the correct delimiter and provide unique, nonempty headers.")
        )
    return names


@dataclass(frozen=True)
class Mapping:
    date_column: int
    description: int
    amount: int
    date_format: str
    decimal: str
    direction: str
    currency: int | None
    fixed: str
    direction_column: int | None
    debit: str
    credit: str
    external_id: int | None


def parse_row(line: int, values: list[str], mapping: Mapping, today: date) -> PreviewRow:
    row = PreviewRow(line=line, errors=[], data={}, repeated=False, match_key="", dedup_key="")
    raw_date = values[mapping.date_column].strip()
    if mapping.date_format == "iso":
        iso = raw_date
    else:
        iso = (
            "-".join(reversed(raw_date.split(".")))
            if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", raw_date)
            else ""
        )
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", iso) or date.fromisoformat(iso) > today:
            row.errors.append("date")
    except ValueError:
        row.errors.append("date")
    description = values[mapping.description]
    if not description.strip() or len(description) > 256:
        row.errors.append("description")
    external = values[mapping.external_id].strip() if mapping.external_id is not None else ""
    if len(external) > 256:
        row.errors.append("id")
    currency = (
        values[mapping.currency].strip().upper() if mapping.currency is not None else mapping.fixed
    )
    if currency not in Currency.values:
        row.errors.append("currency")
    raw = values[mapping.amount].strip()
    amount = Decimal(0)
    if len(raw) > 32 or not re.fullmatch(
        r"[+-]?[0-9]+(?:" + re.escape(mapping.decimal) + r"[0-9]+)?", raw
    ):
        row.errors.append("amount")
    else:
        amount = Decimal(raw.replace(",", "."))
        try:
            if "currency" not in row.errors:
                validate_amount(abs(amount), currency)
        except ValidationError:
            row.errors.append("amount")
    if mapping.direction_column is not None:
        flag = values[mapping.direction_column].strip()
        if amount < 0 or flag not in (mapping.debit, mapping.credit):
            row.errors.append("direction")
        debit = flag == mapping.debit
    else:
        debit = (amount < 0) == (mapping.direction == "negative")
    if not row.errors:
        row.data = dict(
            transaction_date=iso,
            raw_description=description,
            amount=f"{abs(amount):.4f}",
            currency=currency,
            direction=Direction.DEBIT if debit else Direction.CREDIT,
            external_id=external or None,
        )
        if external:
            row.match_key = digest("id", external)
        else:
            row.match_key = digest(
                "fields", iso, description, row.data["amount"], currency, row.data["direction"]
            )
    return row


def parse(
    content: bytes, encoding: str, delimiter: str, mapping: Mapping, today: date
) -> list[PreviewRow]:
    entries = records(content, encoding, delimiter)
    names = next(entries)[1]
    counts: Counter[str] = Counter()
    result = []
    for line, values in entries:
        if len(values) != len(names):
            result.append(
                PreviewRow(
                    line=line, data={}, errors=["width"], repeated=False, match_key="", dedup_key=""
                )
            )
            continue
        row = parse_row(line, values, mapping, today)
        if not row.errors:
            counts[row.match_key] += 1
            row.dedup_key = (
                row.match_key
                if row.data["external_id"]
                else digest(row.match_key, counts[row.match_key])
            )
        result.append(row)
    if not result:
        raise ValidationError(_("The file contains no transactions."))
    for row in result:
        row.repeated = counts[row.match_key] > 1
    return result
