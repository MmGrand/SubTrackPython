from dataclasses import replace
from datetime import date

import pytest
from django.core.exceptions import ValidationError

from apps.imports.forms import MappingForm
from apps.imports.parser import Mapping, headers, parse, parse_row, records
from apps.imports.upload import MAX_BYTES

TODAY = date(2024, 2, 29)
FIELDS = Mapping(0, 1, 2, "iso", ".", "negative", 3, "", None, "", "", None)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251"])
@pytest.mark.parametrize("delimiter", [";", ",", "\t"])
def test_text_formats(encoding: str, delimiter: str) -> None:
    content = (
        delimiter.join(["date", "магазин", "value", "currency"])
        + "\r\n"
        + delimiter.join(["29.02.2024", f'"Тест{delimiter} ""Кафе"""', '"-12,31"', "rub"])
    ).encode(encoding)
    codec = "utf-8-sig" if encoding == "utf-8" else encoding
    assert headers(content, codec, delimiter)[1] == "магазин"
    row = parse(
        content, codec, delimiter, replace(FIELDS, date_format="local", decimal=","), TODAY
    )[0]
    assert not row.errors and row.data["direction"] == "debit"
    assert row.data["raw_description"] == f'Тест{delimiter} "Кафе"'
    assert row.data["amount"] == "12.3100"


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"date,,value",
        b"x,y,X",
        b"PK\x03\x04,1,2",
        b"\xd0\xcf\x11\xe0",
        b"\0,\0,b",
        b"a,b,\xff",
        b'a,b,"x',
    ],
)
def test_bad_header(content: bytes) -> None:
    with pytest.raises(ValidationError):
        headers(content, "utf-8-sig", ",")


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        (0, "01/02/2023", "date"),
        (0, "2023-02-29", "date"),
        (0, "2024-03-01", "date"),
        (1, "  ", "description"),
        (1, "a" * 257, "description"),
        (2, "0", "amount"),
        (2, "2.001", "amount"),
        (2, "1,000", "amount"),
        (2, "1e2", "amount"),
        (2, "1 234.00", "amount"),
        (2, "100000000000000", "amount"),
        (2, "=4+3", "amount"),
        (3, "AAA", "currency"),
    ],
)
def test_row_errors(field: int, value: str, error: str) -> None:
    values = ["2024-02-29", "Shop", "-12", "USD"]
    values[field] = value
    row = parse_row(3, values, FIELDS, TODAY)
    assert error in row.errors and not row.data


def test_mapping_validation_and_directions() -> None:
    names = ["D", "T", "A", "C", "Flag"]
    data = dict(
        date_column="0",
        description="1",
        amount="2",
        date_format="iso",
        decimal=".",
        currency="3",
        direction="column",
        direction_column="4",
        debit="D",
        credit="C",
    )
    for invalid in [
        dict(fixed="USD"),
        dict(currency=""),
        dict(amount="0"),
        dict(debit="C"),
        dict(date_format=""),
        dict(decimal=""),
        dict(direction=""),
        dict(direction="negative"),
        dict(direction_column=""),
        dict(external_id="5"),
    ]:
        assert not MappingForm(names, data | invalid).is_valid()
    form = MappingForm(names, data)
    assert form.is_valid()
    example = ["2024-02-29", "=TEST()", "1", "JPY", "C"]
    assert parse_row(2, example, form.mapping(), TODAY).data["direction"] == "credit"
    for flag in ["", "?", "c"]:
        assert "direction" in parse_row(2, [*example[:4], flag], form.mapping(), TODAY).errors
    assert "amount" in parse_row(2, [*example[:2], "1.1", "JPY", "D"], form.mapping(), TODAY).errors
    assert (
        "direction" in parse_row(2, [*example[:2], "-1", "JPY", "D"], form.mapping(), TODAY).errors
    )
    assert (
        parse_row(2, example, replace(FIELDS, direction="positive"), TODAY).data["direction"]
        == "debit"
    )


def test_size_and_row_limits() -> None:
    payload = b"a,b,c\n" + b"1,2,3\n" * 20_000
    assert len(list(records(payload, "utf-8", ","))) == 20_001
    with pytest.raises(ValidationError):
        list(records(payload + b"1,2,3\n", "utf-8", ","))
    padded = payload.ljust(MAX_BYTES, b" ")
    assert headers(padded, "utf-8", ",") == ["a", "b", "c"]
    with pytest.raises(ValidationError):
        headers(padded + b" ", "utf-8", ",")
    with pytest.raises(ValidationError):
        parse(b"a,b,c,d", "utf-8", ",", FIELDS, TODAY)
