import codecs
import csv
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from threading import Barrier
from typing import cast
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.sessions.models import Session
from django.db import connections
from django.http import StreamingHttpResponse
from django.test import Client
from django.utils import timezone

from apps.accounts import services
from apps.accounts.exports import csv_cell
from apps.accounts.models import Profile, User
from apps.imports import services as imports
from apps.imports.models import DetectionCandidate, ImportBatch, ImportedTransaction, PreviewRow
from apps.imports.parser import Mapping, parse
from apps.notifications import delivery
from apps.notifications.models import EmailDelivery, Notification, ReminderPreference
from apps.subscriptions.models import (
    BillingOccurrence,
    Category,
    FXRate,
    ReplacedRevision,
    ScheduleRevision,
    Subscription,
)

pytestmark = pytest.mark.django_db

PASSWORD = "synthetic-only-A42!"
EXPORT = "/accounts/export/"
DELETE = "/accounts/delete/"
CONFIRMED = {"password": PASSWORD, "confirm": "on"}


def account(email: str) -> User:
    return User.objects.create_user(email, PASSWORD, email_verified_at=timezone.now())


@pytest.fixture
def owner(client: Client) -> User:
    user = account("personal@example.test")
    client.force_login(user)
    return user


def populate(user: User) -> Subscription:
    today = timezone.localdate()
    category = Category.objects.create(owner=user, name=" @audio", color="#122334")
    terms = dict(
        amount=Decimal("10.50"),
        currency="USD",
        interval_n=1,
        interval_unit="month",
        anchor_date=today,
    )
    item = Subscription.objects.create(
        owner=user, category=category, name="  =SUM(2,3)", notes='\t"notes",\n+quoted', **terms
    )
    revision = ScheduleRevision.objects.create(subscription=item, effective_date=today, **terms)
    ReplacedRevision.objects.create(revision=revision, **terms)
    BillingOccurrence.objects.create(
        subscription=item,
        due_date=today,
        currency="USD",
        planned_amount=Decimal("10.50"),
        paid_amount=Decimal("9.99"),
        paid_at=timezone.now(),
        status="paid",
    )
    FXRate.objects.create(
        owner=user, base_currency="RUB", source_currency="USD", rate=Decimal("84.12345678")
    )
    ReminderPreference.objects.create(owner=user)
    note = Notification.objects.create(
        owner=user,
        subscription=item,
        kind="payment",
        event_key=str(item.pk),
        due_date=today,
        offset=1,
    )
    EmailDelivery.objects.create(
        notification=note, lease_token=uuid4(), provider_message_id="private"
    )
    data = b"Date;Name;Amount;Currency\n" + b"".join(
        f"2024-0{month}-01;Audio;-10;USD\n".encode() for month in range(1, 4)
    )
    mapping = Mapping(0, 1, 2, "iso", ".", "negative", 3, "", None, "", "", None)
    rows = parse(data, "utf-8-sig", ";", mapping, today)
    batch = imports.preview(user, "Card", sha256(data).hexdigest(), rows)
    assert imports.confirm(user, batch.pk, 0, 0)
    DetectionCandidate.objects.filter(owner=user).update(
        status="accepted", matched_subscription=item
    )
    return item


def download(client: Client, selection: str, target: User) -> bytes:
    response = client.post(
        EXPORT, {"format": selection, "password": PASSWORD, "owner": str(target.pk)}
    )
    assert response.status_code == 200
    assert "attachment" in response["Content-Disposition"]
    assert "no-store" in response["Cache-Control"]
    assert "private" in response["Cache-Control"]
    return b"".join(cast(Iterator[bytes], cast(StreamingHttpResponse, response).streaming_content))


def test_large_snapshot(client: Client, owner: User) -> None:
    data = b"Date;Name;Amount;Currency\n" + b"".join(
        f"2024-01-01;Synthetic {i};-12.40;USD\n".encode() for i in range(20_000)
    )
    mapping = Mapping(0, 1, 2, "iso", ".", "negative", 3, "", None, "", "", None)
    rows = parse(data, "utf-8-sig", ";", mapping, timezone.localdate())
    batch = imports.preview(owner, "Card", sha256(data).hexdigest(), rows)
    assert imports.confirm(owner, batch.pk, 0, 0)
    result = json.loads(download(client, "json", owner))
    assert len(result["transactions"]) == 20_000
    assert result["transactions"][-1]["amount"] == "12.4000"


@pytest.mark.django_db(transaction=True)
def test_json_snapshot(client: Client, owner: User) -> None:
    mine = populate(owner)
    other = account("other@example.test")
    theirs = populate(other)
    for days in [-1, 1]:
        batch = ImportBatch.objects.create(
            owner=owner,
            source_label="Test",
            fingerprint=str(days),
            total=1,
            invalid=0,
            conflicts=0,
            expires_at=timezone.now() + timedelta(days=days),
        )
        PreviewRow.objects.create(batch=batch, line=2, data={"value": str(days)}, repeated=False)
    content = download(client, "json", other)
    data = json.loads(content)
    assert data["schema_version"] == 1
    assert data["account"]["id"] == str(owner.pk)
    assert data["profile"]["locale"] == owner.profile.locale
    assert data["reminders"]["day_1"]
    assert data["subscriptions"][0]["id"] == str(mine.pk)
    assert data["subscriptions"][0]["notes"] == mine.notes
    assert data["payments"][0]["paid_amount"] == "9.9900"
    assert data["rates"][0]["rate"] == "84.12345678"
    assert data["preview_rows"][0]["data"] == {"value": "1"}
    assert len(data["preview_rows"]) == 1
    assert len(data["imports"]) == 2
    assert len(data["transactions"]) == 3
    assert data["candidates"][0]["matched_subscription_id"] == str(mine.pk)
    for key in [
        "categories",
        "revisions",
        "replaced_revisions",
        "notifications",
        "email_deliveries",
    ]:
        assert len(data[key]) == 1
    for secret in [
        str(other.pk),
        str(theirs.pk),
        other.email,
        owner.password,
        "password",
        "token",
        "private",
        "session",
        "fingerprint",
        "dedup_key",
        client.session.session_key,
    ]:
        assert str(secret).encode() not in content


@pytest.mark.parametrize(
    "prefix", ["=", "+", "-", "@", "\t", "\r", "\n", "  =", "  \tword", "\u2003@"]
)
def test_csv_cell(prefix: str) -> None:
    assert csv_cell(prefix + "42") == "'" + prefix + "42"


@pytest.mark.parametrize("value", [" \n=2", "\r@value", " \t+12", "\u2002-1"])
def test_csv_text_and_decimal(value: str) -> None:
    assert csv_cell(value) == "'" + value
    assert csv_cell(Decimal("-1.2300")) == "-1.2300"


def test_spreadsheets(client: Client, owner: User) -> None:
    mine = populate(owner)
    other = account("other@example.test")
    populate(other)
    Subscription.objects.filter(owner=owner).update(archived_at=timezone.now())
    ScheduleRevision.objects.filter(subscription=mine).update(amount=Decimal("11.51"))
    for selection in ("subscriptions", "payments"):
        content = download(client, selection, other)
        assert content.startswith(codecs.BOM_UTF8)
        (row,) = csv.DictReader(StringIO(content.decode("utf-8-sig"), newline=""))
        if selection == "subscriptions":
            assert row["id"] == str(mine.pk)
            assert row["name"] == "'" + mine.name
            assert row["notes"] == "'" + mine.notes
            assert row["archived_at"]
            assert row["amount"] == "11.5100"
        else:
            assert row["subscription_id"] == str(mine.pk)
            assert row["subscription__name"] == "'" + mine.name
            assert row["paid_amount"] == "9.9900"
            assert row["planned_amount"] == "10.5000"


def test_csv_chunks_and_headers(client: Client, owner: User) -> None:
    empty = download(client, "payments", owner)
    assert len(empty.decode("utf-8-sig").splitlines()) == 1
    item = populate(owner)
    Subscription.objects.filter(pk=item.pk).update(notes="x" * 70_000)
    result = download(client, "subscriptions", owner)
    assert result.count(codecs.BOM_UTF8) == 1
    (row,) = csv.DictReader(StringIO(result.decode("utf-8-sig")))
    assert row["notes"] == "x" * 70_000


def test_delete_cascade(owner: User, client: Client) -> None:
    item = populate(owner)
    other = account("other@example.test")
    theirs = populate(other)
    second = Client()
    second.force_login(owner)
    third = Client()
    third.force_login(other)
    queued = EmailDelivery.objects.get(notification__owner=owner)
    pk = owner.pk
    assert client.post(DELETE, {**CONFIRMED, "owner": str(other.pk)}).status_code == 302
    assert not User.objects.filter(pk=pk).exists()
    assert not Profile.objects.filter(user_id=pk).exists()
    assert not Subscription.objects.filter(pk=item.pk).exists()
    assert not BillingOccurrence.objects.filter(subscription_id=item.pk).exists()
    assert not EmailDelivery.objects.filter(pk=queued.pk).exists()
    assert delivery.deliver(queued) == EmailDelivery.State.CANCELED
    assert not ImportedTransaction.objects.filter(owner_id=pk).exists()
    assert not DetectionCandidate.objects.filter(owner_id=pk).exists()
    assert not ImportBatch.objects.filter(owner_id=pk).exists()
    assert Session.objects.count() == 1
    assert client.get("/settings/").status_code == second.get("/settings/").status_code == 302
    assert third.get("/settings/").status_code == 200
    assert Subscription.objects.filter(pk=theirs.pk).exists()
    assert EmailDelivery.objects.filter(notification__owner=other).exists()
    assert not services.delete_account(pk, PASSWORD)


def test_delete_rollback(owner: User, client: Client) -> None:
    with patch.object(User, "delete", side_effect=RuntimeError), pytest.raises(RuntimeError):
        services.delete_account(owner.pk, PASSWORD)
    assert client.get("/settings/").status_code == 200
    assert client.post(DELETE, {"password": PASSWORD}).status_code == 400
    assert User.objects.filter(pk=owner.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_deletion(owner: User) -> None:
    populate(owner)
    barrier = Barrier(2)

    def remove(_: int) -> bool:
        try:
            barrier.wait(timeout=10)
            return services.delete_account(owner.pk, PASSWORD)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(remove, [1, 2])) == [False, True]
    assert not Session.objects.exists()
    assert not EmailDelivery.objects.exists()
    assert not User.objects.filter(pk=owner.pk).exists()


@pytest.mark.parametrize("path", [DELETE, EXPORT])
def test_access(owner: User, client: Client, path: str) -> None:
    post = {**CONFIRMED, "format": "json"}
    assert Client().post(path, post).status_code == 302
    secure = Client(enforce_csrf_checks=True)
    secure.force_login(owner)
    assert secure.post(path, post).status_code == 403
    assert client.get(path).status_code == (405 if path == EXPORT else 200)
    assert client.post(path, {**post, "password": "bad-pass"}).status_code == 400
    assert User.objects.filter(pk=owner.pk).exists()


def test_limits(owner: User, client: Client) -> None:
    for i in range(5):
        assert (
            client.post(EXPORT, {"format": "invalid"}, REMOTE_ADDR=f"127.0.0.{i}").status_code
            == 400
        )
    assert client.post(DELETE, CONFIRMED).status_code == 429
    assert User.objects.filter(pk=owner.pk).exists()


def test_import_removal(owner: User, client: Client) -> None:
    item = populate(owner)
    batch = ImportBatch.objects.get(owner=owner)
    other = Client()
    other.force_login(account("separate@example.test"))
    url = f"/imports/{batch.pk}/delete/"
    assert other.post(url, {"delete": "confirmed"}).status_code == 404
    assert client.post(url, {"delete": "confirmed"}).status_code == 302
    assert not DetectionCandidate.objects.filter(owner=owner).exists()
    assert not ImportedTransaction.objects.filter(owner=owner).exists()
    assert Subscription.objects.filter(pk=item.pk).exists()
    assert BillingOccurrence.objects.filter(subscription=item).exists()
