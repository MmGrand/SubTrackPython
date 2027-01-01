from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from threading import Barrier

import pytest
from django.db import connections
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.imports import services
from apps.imports.models import Decision, DetectionCandidate, ImportBatch, ImportedTransaction
from apps.imports.parser import Mapping, parse
from apps.subscriptions.models import BillingOccurrence, Category, Subscription

pytestmark = pytest.mark.django_db

MONTHLY = """2024-10-10;Payment SPOTIFY;-10.00;USD
2024-11-10;SPOTIFY;-10.00;USD
2024-12-10;Spotify;-12.00;USD
"""
NEXT = "2025-01-10;Spotify;-13.00;USD\n"
BASE = "/imports/candidates/"


@pytest.fixture
def owner(client: Client) -> User:
    user = User.objects.create_user("patterns@example.test", email_verified_at=timezone.now())
    client.force_login(user)
    return user


def confirm(owner: User, body: str = MONTHLY, source: str = "Card") -> ImportBatch:
    data = ("Date;Shop;Price;Currency\n" + body).encode()
    mapping = Mapping(0, 1, 2, "iso", ".", "negative", 3, "", None, "", "", None)
    rows = parse(data, "utf-8-sig", ";", mapping, timezone.localdate())
    batch = services.preview(owner, source, sha256(data).hexdigest(), rows)
    result = services.confirm(owner, batch.pk, 0, 0)
    assert result
    return result


def terms(owner: User) -> dict[str, str]:
    category = Category.objects.create(owner=owner, name="Audio", color="#112233")
    return dict(
        name="Music",
        category=str(category.pk),
        amount="13",
        currency="JPY",
        interval_unit="week",
        interval_n="2",
        anchor_date=timezone.localdate().isoformat(),
        revision="0",
    )


def test_statement(owner: User, client: Client) -> None:
    first = confirm(owner, MONTHLY.splitlines(keepends=True)[0])
    assert not DetectionCandidate.objects.exists()
    second = confirm(
        owner,
        MONTHLY.split("\n", 1)[1]
        + """2024-10-10;Spotify;-10.00;USD
2024-12-15;Spotify;10.00;USD
2024-12-15;Spotify;-10.00;RUB
2024-12-15;Spotify 2;-10.00;USD
2024-01-01;Weekly;-7;EUR
2024-01-08;Weekly;-7;EUR
2024-01-15;Weekly;-7;EUR
2023-02-28;Annual;-80;JPY
2024-02-29;Annual;-81;JPY
2024-01-01;Shop;-8;RUB
2024-01-17;Shop;-9;RUB
2024-02-04;Shop;-10;RUB
""",
        "Other",
    )
    assert set(DetectionCandidate.objects.values_list("merchant", "cycle")) == {
        ("spotify", "month"),
        ("weekly", "week"),
        ("annual", "year"),
    }
    item = DetectionCandidate.objects.get(merchant="spotify")
    assert item.variable and item.suggested_amount == 10 and item.matches == item.intervals == 2
    assert item.evidence.count() == 4 and item.suggested_anchor.isoformat() == "2025-01-10"
    assert client.get(BASE).status_code == 200
    response = client.get(f"{BASE}{item.pk}/")
    assert response.status_code == 200
    assert all(value in response.content for value in (b"SPOTIFY", b"Card", b"Other", b"2025"))
    assert not Subscription.objects.exists() and not BillingOccurrence.objects.exists()
    services.remove(owner, first.pk, True)
    item.refresh_from_db()
    assert item.evidence.count() == 3
    assert second.operations.filter(candidate=None).count() >= 3
    services.remove(owner, second.pk, True)
    assert not DetectionCandidate.objects.exists()


def test_edit_and_accept(owner: User, client: Client) -> None:
    batch = confirm(owner)
    item = DetectionCandidate.objects.get()
    url = f"{BASE}{item.pk}/new/"
    data = terms(owner)
    form = client.get(url).context["form"]
    assert form.initial["currency"] == "USD" and form.initial["interval_unit"] == "month"
    assert form.initial["anchor_date"] >= timezone.localdate()
    assert client.post(url, {**data, "amount": "1.5"}).status_code == 400
    assert client.post(url, {**data, "anchor_date": "2020-01-01"}).status_code == 400
    assert not Subscription.objects.exists()
    response = client.post(url, data)
    assert response.status_code == 302
    sub = Subscription.objects.get()
    assert response["Location"] == reverse("subscriptions:detail", args=[sub.pk])
    assert (sub.name, sub.currency, sub.amount, sub.interval_unit, sub.interval_n) == (
        "Music",
        "JPY",
        Decimal(13),
        "week",
        2,
    )
    assert client.post(url, data)["Location"] == response["Location"]
    assert Subscription.objects.count() == 1
    assert BillingOccurrence.objects.filter(
        subscription=sub, due_date=timezone.localdate()
    ).exists()
    assert not BillingOccurrence.objects.exclude(status="pending").exists()
    assert client.get(response["Location"]).status_code == 200
    assert b"Music" in client.get("/calendar/").content
    more = confirm(owner, NEXT)
    item.refresh_from_db()
    assert item.status == Decision.ACCEPTED and item.matched_subscription == sub
    assert item.evidence.count() == 4 and item.maximum == 13
    services.remove(owner, more.pk, True)
    item.refresh_from_db()
    assert item.maximum == 12 and item.evidence.count() == 3
    services.remove(owner, batch.pk, True)
    assert Subscription.objects.get() == sub and not DetectionCandidate.objects.exists()


def test_rejection_and_revision(owner: User, client: Client) -> None:
    batch = confirm(owner)
    item = DetectionCandidate.objects.get()
    url = f"{BASE}{item.pk}/"
    assert client.post(url + "reject/", {"revision": 0}).status_code == 302
    assert services.confirm(owner, batch.pk, 0, 0) == batch
    confirm(owner, "2024-12-10;Spotify;-12;USD\n", "Other")
    item.refresh_from_db()
    assert item.status == Decision.REJECTED
    assert b"spotify" not in client.get(BASE).content
    assert b"spotify" in client.get(BASE + "?status=rejected").content
    confirm(owner, NEXT)
    item.refresh_from_db()
    assert item.status == Decision.PENDING
    assert client.post(url + "new/", terms(owner)).status_code == 302
    assert not Subscription.objects.exists()
    assert client.post(url + "reject/", {"revision": item.revision}).status_code == 302
    item.refresh_from_db()
    assert item.status == Decision.REJECTED


def test_link_permissions(owner: User, client: Client) -> None:
    confirm(owner)
    item = DetectionCandidate.objects.get()
    url = f"{BASE}{item.pk}/"
    other = User.objects.create_user("outside@example.test", email_verified_at=timezone.now())
    other_client = Client()
    other_client.force_login(other)
    assert b"spotify" not in other_client.get(BASE).content
    for suffix in ("", "new/"):
        assert other_client.get(url + suffix).status_code == 404
    for suffix in ("link/", "reject/", "new/"):
        assert (
            other_client.post(url + suffix, dict(revision=0, subscription=item.pk)).status_code
            == 404
        )
        assert Client(enforce_csrf_checks=True).post(url + suffix).status_code == 403
    for suffix in ("link/", "reject/"):
        assert client.get(url + suffix).status_code == 405
    data = terms(other)
    assert client.post(url + "new/", data).status_code == 404
    subscription = Subscription.objects.create(
        owner=other,
        name="Existing",
        category=Category.objects.get(owner=other),
        amount=Decimal(25),
        currency="USD",
        interval_n=1,
        interval_unit="month",
        anchor_date=timezone.localdate(),
    )
    assert (
        client.post(url + "link/", dict(revision=0, subscription=subscription.pk)).status_code
        == 404
    )
    subscription.owner = owner
    subscription.category = Category.objects.create(owner=owner, name="Books", color="#123456")
    subscription.save()
    assert b"Existing" in client.get(url).content
    for _ in range(2):
        assert (
            client.post(url + "link/", dict(revision=0, subscription=subscription.pk)).status_code
            == 302
        )
    item.refresh_from_db()
    assert item.matched_subscription == subscription and item.status == Decision.ACCEPTED
    assert not BillingOccurrence.objects.exists()
    assert subscription.amount == Subscription.objects.get().amount
    assert client.get(url).status_code == 200
    owner.delete()
    assert not DetectionCandidate.objects.exists()
    assert not ImportedTransaction.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_racing_accepts(owner: User) -> None:
    confirm(owner)
    item = DetectionCandidate.objects.get()
    group = Category.objects.create(owner=owner, name="Games", color="#123456")
    barrier = Barrier(2)

    def accept(_: int) -> Subscription | None:
        try:
            draft = Subscription(
                owner=owner,
                category=group,
                name="Games",
                amount=Decimal(25),
                currency="USD",
                interval_n=1,
                interval_unit="month",
                anchor_date=timezone.localdate(),
            )
            connections["default"].ensure_connection()
            barrier.wait(timeout=10)
            return services.resolve_candidate(owner, item.pk, 0, draft=draft)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(accept, [0, 1]))
    assert results == [Subscription.objects.get()] * 2


def test_rollback(owner: User, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(services, "refresh", fail)
    with pytest.raises(RuntimeError):
        confirm(owner)
    assert not ImportedTransaction.objects.exists()
    assert not ImportBatch.objects.get().confirmed


def test_currency_and_first_category(owner: User, client: Client) -> None:
    confirm(owner, MONTHLY + MONTHLY.replace("USD", "EUR"))
    assert DetectionCandidate.objects.count() == 2
    item = DetectionCandidate.objects.get(currency="EUR")
    assert item.evidence.count() == 3
    url = f"{BASE}{item.pk}/new/"
    category = reverse("category-new") + f"?candidate={item.pk}"
    assert category.encode() in client.get(url).content
    assert client.post(category, {"name": "First", "color": "#223344"})["Location"] == url
    assert b"id_category" in client.get(url).content
    assert client.get(BASE + "?status=invalid").status_code == 400
    assert client.post(f"{BASE}{item.pk}/link/", {"subscription": "broken"}).status_code == 400
    assert client.post(f"{BASE}{item.pk}/reject/").status_code == 400


def test_yen_median_and_pagination(owner: User, client: Client) -> None:
    confirm(owner, "2023-02-28;Yearly;-80;JPY\n2024-02-29;Yearly;-81;JPY\n")
    item = DetectionCandidate.objects.get()
    assert item.suggested_amount == Decimal("80.5")
    assert item.score == "low" and item.suggested_anchor.isoformat() == "2025-02-28"
    url = f"{BASE}{item.pk}/"
    initial = client.get(url + "new/").context["form"].initial
    assert (initial["currency"], initial["interval_unit"], initial["amount"]) == (
        "JPY",
        "year",
        Decimal("81"),
    )
    confirm(
        owner,
        "".join(
            MONTHLY.replace("Spotify", f"Audio{i}").replace("SPOTIFY", f"Audio{i}")
            for i in range(25)
        ),
    )
    assert len(client.get(BASE).context["page"]) == 25
    assert len(client.get(BASE + "?page=2").context["page"]) == 1


def test_concurrent_evidence_change(owner: User, client: Client) -> None:
    confirm(owner)
    item = DetectionCandidate.objects.get()
    confirm(owner, NEXT)
    with pytest.raises(services.DecisionConflict):
        services.resolve_candidate(owner, item.pk, item.revision)
    assert client.post(f"{BASE}{item.pk}/reject/", {"revision": 0}).status_code == 302
    item.refresh_from_db()
    assert item.status == Decision.PENDING and item.revision == 1
    assert client.post(f"{BASE}{item.pk}/reject/", {"revision": 1}).status_code == 302
    assert client.get(f"{BASE}{item.pk}/new/").status_code == 302
    assert client.post(f"{BASE}{item.pk}/reject/", {"revision": 1}).status_code == 302
    item.refresh_from_db()
    assert item.status == Decision.REJECTED
