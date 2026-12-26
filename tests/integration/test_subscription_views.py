from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions import selectors, services
from apps.subscriptions.models import (
    BillingOccurrence,
    CatalogService,
    Category,
    ReplacedRevision,
    ScheduleRevision,
    Subscription,
)

pytestmark = pytest.mark.django_db

LIST = "/subscriptions/"
NEW = "/subscriptions/new/"
CATEGORIES = "/settings/categories/"


@pytest.fixture
def owner(client: Client) -> User:
    user = User.objects.create_user("test04@example.test", email_verified_at=timezone.now())
    client.force_login(user)
    return user


@pytest.fixture
def category(owner: User) -> Category:
    return Category.objects.create(owner=owner, name="Arts", color="#5542ab")


@pytest.fixture
def data(category: Category) -> dict[str, str]:
    return {
        "name": "Monthly classes",
        "amount": "10.50",
        "currency": "EUR",
        "interval_n": "1",
        "interval_unit": "month",
        "anchor_date": "2024-01-31",
        "category": str(category.pk),
    }


@pytest.fixture
def item(client: Client, data: dict[str, str]) -> Subscription:
    response = client.post(NEW, data)
    assert response.status_code == 302, response.content.decode()[-1500:]
    return Subscription.objects.get()


def test_crud_and_history(client: Client, item: Subscription, data: dict[str, str]) -> None:
    url = f"{LIST}{item.pk}/"
    today = timezone.localdate()
    assert client.get(url).status_code == 200
    assert b"Monthly classes" in client.get("/dashboard/").content
    assert b"No subscriptions yet" not in client.get("/dashboard/").content
    assert client.get(f"{url}edit/").status_code == 200
    assert (
        client.post(f"{url}edit/", {**data, "amount": "18", "effective_date": today}).status_code
        == 302
    )
    assert (
        client.post(f"{url}edit/", {**data, "amount": "20", "effective_date": today}).status_code
        == 302
    )
    item.refresh_from_db()
    assert item.amount == 20
    revision = ScheduleRevision.objects.get()
    assert revision.effective_date == today and revision.anchor_date == date(2024, 1, 31)
    assert list(
        ReplacedRevision.objects.order_by("replaced_at").values_list("amount", flat=True)
    ) == [Decimal("10.50"), Decimal("18")]
    edit = {**data, "amount": "20", "effective_date": today, "notes": "<b>Personal</b>"}
    assert client.post(f"{url}edit/", edit).status_code == 302
    assert ReplacedRevision.objects.count() == 2
    assert b"&lt;b&gt;Personal&lt;/b&gt;" in client.get(url).content
    assert client.get(f"{url}pause/").status_code == 200
    assert client.post(f"{url}pause/").status_code == 302
    item.refresh_from_db()
    assert item.status == "paused" and item.pause_at == today
    assert client.post(f"{url}pause/").status_code == 400
    assert (
        client.post(f"{url}resume/", {"anchor_date": today - timedelta(days=1)}).status_code == 400
    )
    start = today + timedelta(days=3)
    assert client.post(f"{url}resume/", {"anchor_date": start}).status_code == 302
    item.refresh_from_db()
    assert item.status == "active" and item.pause_at is None and item.anchor_date == start
    assert ScheduleRevision.objects.get().anchor_date == start
    assert ReplacedRevision.objects.count() == 3
    assert client.post(f"{url}cancel/").status_code == 302
    item.refresh_from_db()
    assert item.status == "canceled" and item.cancel_at == today
    assert client.post(f"{url}resume/", {"anchor_date": today}).status_code == 302
    assert client.post(f"{url}cancel/").status_code == 302
    assert client.post(f"{url}archive/").status_code == 302
    item.refresh_from_db()
    assert item.archived_at and item.status == "canceled"
    assert client.get(url).status_code == 200
    assert client.post(f"{url}edit/", edit).status_code == 404
    assert client.post(f"{url}resume/", {"anchor_date": today}).status_code == 400
    assert item.name.encode() not in client.get(LIST).content
    assert item.name.encode() in client.get(LIST, {"status": "archived"}).content


def test_future_price_and_local_date(client: Client, owner: User, data: dict[str, str]) -> None:
    owner.profile.timezone = "Pacific/Auckland"
    owner.profile.save()
    with patch("django.utils.timezone.now", return_value=datetime(2026, 12, 31, 15, tzinfo=UTC)):
        assert client.post(NEW, data).status_code == 302
        item = Subscription.objects.get()
        edit = f"{LIST}{item.pk}/edit/"
        assert ScheduleRevision.objects.get().effective_date == date(2027, 1, 1)
        assert (
            client.post(edit, {**data, "effective_date": "2026-12-31", "amount": "13"}).status_code
            == 400
        )
        assert (
            client.post(edit, {**data, "effective_date": "2027-01-02", "amount": "14"}).status_code
            == 302
        )
        item.refresh_from_db()
        assert item.amount == Decimal("10.50")
        assert client.get(f"{LIST}{item.pk}/").context["current"].amount == Decimal("10.50")
        future = ScheduleRevision.objects.get(effective_date="2027-01-02")
        assert future.amount == 14 and future.anchor_date == item.anchor_date
        assert (
            client.get(edit, {"revision": str(future.pk)}).context["form"].initial["amount"] == 14
        )
        assert client.get(edit, {"revision": str(uuid4())}).status_code == 404
    with patch("django.utils.timezone.now", return_value=datetime(2027, 1, 1, 15, tzinfo=UTC)):
        assert client.get(f"{LIST}{item.pk}/").context["current"].amount == 14
        assert b"14" in client.get(LIST, {"sort": "amount"}).content
        assert (
            client.post(edit, {**data, "effective_date": "2027-01-02", "amount": "15"}).status_code
            == 302
        )
        assert ScheduleRevision.objects.count() == 2
        assert ReplacedRevision.objects.get().amount == 14
        assert ScheduleRevision.objects.get(effective_date="2027-01-01").amount == Decimal("10.50")


@pytest.mark.parametrize("action", ["pause", "cancel", "archive"])
def test_only_void_unpaid_from_today(client: Client, item: Subscription, action: str) -> None:
    today = timezone.localdate()
    for offset, state in [
        (-1, "pending"),
        (0, "pending"),
        (1, "paid"),
        (2, "skipped"),
        (3, "pending"),
    ]:
        BillingOccurrence.objects.update_or_create(
            subscription=item,
            due_date=today + timedelta(days=offset),
            defaults={
                "planned_amount": item.amount,
                "currency": item.currency,
                "status": state,
                "paid_at": timezone.now() if state == "paid" else None,
                "paid_amount": item.amount if state == "paid" else None,
            },
        )
    assert client.post(f"{LIST}{item.pk}/{action}/").status_code == 302
    events = selectors.occurrences(item.owner, item.pk)
    assert not events.filter(status="pending", due_date__gte=today).exists()
    assert list(
        events.filter(due_date__lte=today + timedelta(days=3)).values_list("status", flat=True)
    ) == [
        "pending",
        "void",
        "paid",
        "skipped",
        "void",
    ]


@pytest.mark.parametrize(
    "invalid",
    [
        {"name": " "},
        {"amount": "0"},
        {"currency": "JPY"},
        {"amount": "1.009"},
        {"amount": "NaN"},
        {"interval_n": "1.2"},
        {"interval_n": "366"},
        {"interval_unit": "other"},
        {"trial_end": "2026-01-01"},
        {"anchor_date": "not a date"},
        {"category": "invalid"},
    ],
)
def test_invalid_form_is_atomic(
    client: Client, item: Subscription, data: dict[str, str], invalid: dict[str, str]
) -> None:
    for url in (NEW, f"{LIST}{item.pk}/edit/"):
        response = client.post(
            url, {**data, "name": "changed", "effective_date": timezone.localdate(), **invalid}
        )
        assert response.status_code == 400 and response.context["form"].errors
    assert Subscription.objects.get().name == item.name
    assert ScheduleRevision.objects.count() == 1 and not ReplacedRevision.objects.exists()


def test_categories_and_catalog(client: Client, owner: User) -> None:
    assert client.get(NEW).status_code == 200
    fields = {"name": " Music ", "color": "#f26342"}
    assert client.post(CATEGORIES + "new/?next=new", fields).headers["Location"] == NEW
    category = Category.objects.get()
    assert category.name == "Music"
    assert client.post(CATEGORIES + "new/", {**fields, "name": "music"}).status_code == 400
    assert client.post(CATEGORIES + "new/", {**fields, "color": "blue"}).status_code == 400
    url = f"{CATEGORIES}{category.pk}/"
    assert client.post(url + "edit/", {**fields, "name": "Lessons"}).status_code == 302
    service = CatalogService.objects.create(name="Studio", icon_key="design")
    data = {
        "category": str(category.pk),
        "catalog_service": str(service.pk),
        "name": "Design",
        "anchor_date": "2026-12-01",
        "trial_end": "2026-12-01",
        "amount": "150",
        "currency": "JPY",
        "interval_n": 365,
        "interval_unit": "week",
    }
    assert client.post(NEW, data).status_code == 302
    item = Subscription.objects.get()
    assert item.trial_end == item.anchor_date
    assert client.get(url + "archive/").status_code == 200
    assert client.post(url + "archive/").status_code == 302
    service.is_active = False
    service.save()
    assert client.post(NEW, data).status_code == 400
    assert (
        client.post(
            NEW,
            {
                **data,
                "category": str(
                    Category.objects.create(owner=owner, name="Other", color="#666666").pk
                ),
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"{LIST}{item.pk}/edit/",
            {**data, "effective_date": timezone.localdate(), "name": "New"},
        ).status_code
        == 302
    )
    assert Subscription.objects.get().category.name == "Lessons"
    assert b"Lessons" in client.get(CATEGORIES).content


def test_owner_scope_and_csrf(client: Client, item: Subscription, data: dict[str, str]) -> None:
    other = User.objects.create_user("second@example.test", email_verified_at=timezone.now())
    foreign = Category.objects.create(owner=other, name="Hidden", color="#ffffff")
    assert client.post(NEW, {**data, "category": str(foreign.pk)}).status_code == 404
    assert (
        client.post(f"{LIST}{item.pk}/edit/", {**data, "category": str(foreign.pk)}).status_code
        == 404
    )
    assert client.get(LIST, {"category": str(foreign.pk)}).status_code == 404
    url = f"{LIST}{item.pk}/"
    endpoints = [LIST, NEW, url, url + "edit/", CATEGORIES, CATEGORIES + "new/"]
    endpoints += [url + action + "/" for action in ["pause", "resume", "cancel", "archive"]]
    endpoints += [f"{CATEGORIES}{item.category_id}/{action}/" for action in ["edit", "archive"]]
    guest = Client()
    protected = Client(enforce_csrf_checks=True)
    protected.force_login(item.owner)
    client.force_login(other)
    for endpoint in endpoints:
        assert guest.get(endpoint).status_code == 302
        assert protected.post(endpoint).status_code == 403
        if endpoint in (LIST, NEW, CATEGORIES, CATEGORIES + "new/"):
            assert item.name.encode() not in client.get(endpoint).content
        else:
            assert client.get(endpoint).status_code == 404
            assert client.post(endpoint, data).status_code == (405 if endpoint == url else 404)
    assert client.post(NEW, data).status_code == 404
    assert client.post(LIST).status_code == 405
    assert client.post(CATEGORIES).status_code == 405
    assert Subscription.objects.get().status == "active"


def test_filters_pagination_and_query_count(client: Client, item: Subscription) -> None:
    Subscription.objects.bulk_create(
        [
            Subscription(
                owner=item.owner,
                category=item.category,
                name=f"Monthly {n:02}",
                amount=n,
                currency="EUR",
                interval_unit="week",
                anchor_date=item.anchor_date,
            )
            for n in range(1, 27)
        ]
    )
    filters = {
        "q": "monthly",
        "category": str(item.category_id),
        "status": "active",
        "sort": "-amount",
    }
    with CaptureQueriesContext(connection) as queries:
        response = client.get(LIST, filters)
    assert len(queries) <= 10
    assert response.status_code == 200
    assert len(response.context["page"]) == 25
    assert response.context["page"][0].amount == 26
    assert b"page=2" in response.content and b"q=monthly" in response.content
    assert len(client.get(LIST, {**filters, "page": "2"}).context["page"]) == 2
    assert client.get(LIST, {"status": "paused"}).context["page"].paginator.count == 0
    assert client.get(LIST, {"sort": "invalid"}).status_code == 400
    assert client.get(LIST, {"sort": "anchor_date"}).status_code == 200


def test_scheduled_replacement_and_resume(
    client: Client, item: Subscription, data: dict[str, str]
) -> None:
    today = timezone.localdate()
    future = today + timedelta(days=7)
    url = f"{LIST}{item.pk}/"
    edited = {**data, "effective_date": future, "amount": "17,25"}
    assert client.post(url + "edit/", edited).status_code == 302
    revision = ScheduleRevision.objects.get(effective_date=future)
    assert revision.amount == Decimal("17.25")
    assert client.post(url + "edit/", {**edited, "amount": "22,90"}).status_code == 302
    assert ReplacedRevision.objects.get(revision=revision).amount == Decimal("17.25")
    assert client.post(url + "pause/").status_code == 302
    anchor = today + timedelta(days=10)
    assert client.post(url + "resume/", {"anchor_date": anchor}).status_code == 302
    revision.refresh_from_db()
    assert revision.anchor_date == anchor and revision.amount == Decimal("22.90")
    assert revision.replacedrevision_set.count() == 2
    assert ScheduleRevision.objects.count() == 2
    assert "17,25" in client.get(url).content.decode()
    assert "17,25" not in client.get(LIST).content.decode()
    assert client.get(LIST).context["page"][0].current_revisions[0].amount == item.amount


def test_workspace_locales_and_invalid_inputs(
    owner: User, client: Client, item: Subscription, data: dict[str, str]
) -> None:
    assert "Новая подписка" in client.get(NEW).content.decode()
    assert "История цен" in client.get(f"{LIST}{item.pk}/").content.decode()
    owner.profile.locale = "en"
    owner.profile.save()
    assert b"New subscription" in client.get(NEW).content
    assert b"Price history" in client.get(f"{LIST}{item.pk}/").content
    assert b"csrfmiddlewaretoken" in client.get(f"{LIST}{item.pk}/pause/").content
    assert (
        client.post(f"{LIST}{item.pk}/resume/", {"anchor_date": timezone.localdate()}).status_code
        == 400
    )
    for fields in ({"currency": "?"}, {"currency": "JPY", "amount": "0.001"}, {"category": ""}):
        response = client.post(NEW, {**data, **fields})
        assert response.status_code == 400 and b'aria-invalid="true"' in response.content
    assert client.get(LIST, {"category": "malformed"}).status_code == 400
    assert client.get(LIST, {"status": "canceled"}).context["page"].paginator.count == 0
    assert Subscription.objects.count() == ScheduleRevision.objects.count() == 1


def test_inactive_choices_and_archived_category(
    client: Client, item: Subscription, data: dict[str, str]
) -> None:
    category = item.category
    category.archived_at = timezone.now()
    category.save()
    service = CatalogService.objects.create(name="Offline", icon_key="books", is_active=False)
    assert client.get(NEW).context["has_categories"] is False
    assert client.post(NEW, data).status_code == 400
    live = Category.objects.create(owner=item.owner, name="Live", color="#6652ef")
    assert (
        client.post(
            NEW, {**data, "category": str(live.pk), "catalog_service": str(service.pk)}
        ).status_code
        == 400
    )
    other = client.post(NEW, {**data, "category": str(live.pk)})
    assert other.status_code == 302
    edit = other.headers["Location"] + "edit/"
    assert client.post(edit, {**data, "effective_date": timezone.localdate()}).status_code == 400
    assert client.get(f"{LIST}{item.pk}/edit/").status_code == 200
    assert item.category.name.encode() in client.get(f"{LIST}{item.pk}/").content


@pytest.mark.django_db(transaction=True)
def test_concurrent_edits_keep_both_prices(item: Subscription) -> None:
    def update(price: int) -> None:
        try:
            draft = selectors.get_subscription(item.owner, item.pk)
            draft.amount = Decimal(price)
            services.save_subscription(item.owner, draft, timezone.localdate())
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(update, [20, 30]))
    assert ScheduleRevision.objects.count() == 1
    assert {
        ScheduleRevision.objects.get().amount,
        *ReplacedRevision.objects.values_list("amount", flat=True),
    } == {Decimal("10.50"), Decimal(20), Decimal(30)}


def test_scheduled_edit_retains_date_and_history(
    client: Client, item: Subscription, data: dict[str, str]
) -> None:
    today = timezone.localdate()
    later = today + timedelta(days=14)
    edit = f"{LIST}{item.pk}/edit/"
    assert client.post(edit, {**data, "amount": "31", "effective_date": later}).status_code == 302
    revision = ScheduleRevision.objects.get(effective_date=later)
    future_edit = f"{edit}?revision={revision.pk}"
    assert client.get(future_edit).context["form"].fields["effective_date"].disabled
    assert (
        client.post(future_edit, {**data, "effective_date": today, "amount": "32"}).status_code
        == 302
    )
    revision.refresh_from_db()
    assert revision.amount == 32
    assert ReplacedRevision.objects.get(revision=revision).amount == 31
    assert ScheduleRevision.objects.get(effective_date=today).amount == item.amount
    second = client.post(NEW, {**data, "name": "Other"})
    assert (
        client.get(second.headers["Location"] + "edit/", {"revision": str(revision.pk)}).status_code
        == 404
    )


def test_get_confirmations_and_invalid_resume_are_read_only(
    client: Client, item: Subscription
) -> None:
    url = f"{LIST}{item.pk}/"
    for action in ("pause", "cancel", "archive"):
        assert client.get(url + action + "/").status_code == 200
    item.refresh_from_db()
    assert not item.archived_at and item.status == "active"
    assert client.post(url + "pause/").status_code == 302
    assert client.post(url + "resume/").status_code == 400
    item.refresh_from_db()
    assert item.status == "paused"
    assert not ReplacedRevision.objects.exists()
    assert client.post(url + "archive/").status_code == 302
    assert client.post(url + "archive/").status_code == 400
    assert client.post(url + "pause/").status_code == 400
    assert client.post(url + "cancel/").status_code == 400


def test_catalog_archived_categories_and_long_inputs(client: Client, item: Subscription) -> None:
    service = CatalogService.objects.create(name="Audio", icon_key="music")
    item.catalog_service = service
    item.name = "a" * 160
    item.save()
    for url in (LIST, f"{LIST}{item.pk}/", f"{LIST}{item.pk}/edit/"):
        page = client.get(url)
        assert page.status_code == 200 and item.name.encode() in page.content
    assert b"service music" in client.get(LIST).content
    assert b"data-category=" not in client.get(LIST).content
    assert client.get(LIST, {"q": "a" * 161}).status_code == 400


@pytest.mark.parametrize(("locale", "manual"), [("ru", "29.02.2028"), ("en", "02/29/2028")])
def test_calendar_and_manual_date_entry(
    client: Client, owner: User, data: dict[str, str], locale: str, manual: str
) -> None:
    owner.profile.locale = locale
    owner.profile.save()
    content = client.get(NEW).content
    assert content.count(b'type="date"') == 2
    assert content.count(b'<dialog id="date-picker"') == 1
    assert b"/static/js/date-picker.js" in content
    assert b'id="id_anchor_date"' in content and b'id="id_trial_end"' in content
    for incomplete in (manual[:6], manual[:8], manual[:9]):
        response = client.post(NEW, {**data, "anchor_date": incomplete})
        assert response.status_code == 400
        assert "anchor_date" in response.context["form"].errors
    assert not Subscription.objects.exists()
    assert client.post(NEW, {**data, "anchor_date": manual, "trial_end": manual}).status_code == 302
    item = Subscription.objects.get()
    assert item.anchor_date == item.trial_end == date(2028, 2, 29)
    url = f"{LIST}{item.pk}/"
    assert b'value="2028-02-29"' in client.get(url + "edit/").content
    assert b"date-picker.js" not in client.get(url + "pause/").content
    assert client.post(url + "pause/").status_code == 302
    assert b"date-picker.js" in client.get(url + "resume/").content
    assert b"date-picker.js" not in client.get(url + "archive/").content
