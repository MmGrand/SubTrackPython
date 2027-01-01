"""Run explicitly with pytest -s tests/performance.py on a disposable PostgreSQL test DB."""

from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from math import ceil
from time import perf_counter

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.imports.models import DetectionCandidate, ImportedTransaction
from apps.imports.parser import Mapping, parse
from apps.imports.services import confirm, preview
from apps.subscriptions.models import Category, Subscription
from apps.subscriptions.services import save_subscription

pytestmark = pytest.mark.django_db(transaction=True)

READS = ("/dashboard/", "/subscriptions/", "/calendar/", "/payments/", "/analytics/")


def seed(owner: User, start: int, end: int) -> None:
    category, _ = Category.objects.get_or_create(owner=owner, name="Music", color="#122334")
    today = timezone.localdate()
    for index in range(start, end):
        draft = Subscription(
            owner=owner,
            category=category,
            name=f"Service {index}",
            amount=Decimal("10.50"),
            currency="USD",
            interval_n=1,
            interval_unit="month",
            anchor_date=today,
        )
        save_subscription(owner, draft, today)


def count_queries(client: Client, path: str) -> int:
    with CaptureQueriesContext(connection) as queries:
        assert client.get(path).status_code == 200
    return len(queries)


def test_capacity(client: Client) -> None:
    call_command("migrate", check_unapplied=True, interactive=False, verbosity=0)
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_version")
        print(f"PostgreSQL {cursor.fetchone()[0]}")
    users = [
        User.objects.create_user(f"bench{i}@example.test", email_verified_at=timezone.now())
        for i in range(10)
    ]
    owner = users[0]
    client.force_login(owner)
    seed(owner, 0, 5)
    small = {path: count_queries(client, path) for path in READS}
    seed(owner, 5, 100)
    for user in users[1:]:
        seed(user, 0, 100)
    assert Subscription.objects.count() == 1000
    large = {}
    for path in READS:
        large[path] = count_queries(client, path)
        for _ in range(5):
            assert client.get(path).status_code == 200
        timings = []
        for _ in range(50):
            start = perf_counter()
            response = client.get(path)
            timings.append((perf_counter() - start) * 1000)
            assert response.status_code == 200
        p95 = sorted(timings)[ceil(len(timings) * 0.95) - 1]
        print(f"{path} SQL {small[path]} -> {large[path]}, p95 {p95:.1f} ms")

    rows = "".join(
        f"{date(2023, 1, 1) + timedelta(days=(i % 5) * 7)};Synthetic {i // 5};-9.99;USD\n"
        for i in range(20000)
    )
    data = ("Date;Shop;Price;Currency\n" + rows).encode()
    mapping = Mapping(0, 1, 2, "iso", ".", "negative", 3, "", None, "", "", None)
    start = perf_counter()
    parsed = parse(data, "utf-8-sig", ";", mapping, timezone.localdate())
    batch = preview(owner, "Card", sha256(data).hexdigest(), parsed)
    result = confirm(owner, batch.pk, 0, 0)
    print(f"20k import {perf_counter() - start:.2f} s")
    assert result and result.imported == 20000
    assert ImportedTransaction.objects.filter(owner=owner, candidate__isnull=False).count() == 20000
    assert DetectionCandidate.objects.filter(owner=owner).count() == 4000
    assert small == large
