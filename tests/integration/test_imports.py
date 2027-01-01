from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from time import perf_counter

import pytest
from django.core.files.uploadedfile import InMemoryUploadedFile, SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.imports import services
from apps.imports.models import ImportBatch, ImportedTransaction, PreviewRow
from apps.imports.parser import Mapping, parse
from apps.imports.upload import MAX_BYTES

pytestmark = pytest.mark.django_db

HEADER = b"Date;Description;Amount;ID\n"
ROW = b"2024-02-29;Test cafe;-45.20;id01\n"
COLUMNS = Mapping(0, 1, 2, "iso", ".", "negative", None, "RUB", None, "", "", 3)


@pytest.fixture
def owner(client: Client) -> User:
    user = User.objects.create_user("csv@example.test", email_verified_at=timezone.now())
    client.force_login(user)
    return user


def start(user: User, body: bytes = ROW, source: str = "Primary") -> ImportBatch:
    content = HEADER + body
    rows = parse(content, "utf-8-sig", ";", COLUMNS, timezone.localdate())
    return services.preview(user, source, sha256(content).hexdigest(), rows)


def upload(content: bytes) -> dict[str, object]:
    return dict(
        statement=SimpleUploadedFile("test.csv", content),
        encoding="utf-8-sig",
        delimiter=";",
        source_label="Card",
    )


def test_wizard(client: Client, owner: User, caplog: pytest.LogCaptureFixture) -> None:
    content = HEADER + ROW + b"2024-01-02;=<script>synthetic</script>;12.25;id02\nbad;bad;zero;\n"
    assert client.get("/imports/").status_code == 200
    step = client.post("/imports/headers/", upload(content))
    assert step.context["mapping"]
    assert not ImportBatch.objects.exists()
    mapping = dict(
        date_column="0",
        description="1",
        amount="2",
        external_id="3",
        fixed="USD",
        direction="negative",
        date_format="iso",
        decimal=".",
        token=step.context["token"],
    )
    mismatch = client.post("/imports/preview/", {**upload(content + ROW), **mapping})
    assert mismatch.context["form"].errors and not ImportBatch.objects.exists()
    response = client.post("/imports/preview/", {**upload(content), **mapping}, follow=True)
    assert response.status_code == 200
    assert b"&lt;script&gt;" in response.content
    assert "no-store" in response["Cache-Control"]
    batch = ImportBatch.objects.get()
    assert (batch.total, batch.invalid, batch.conflicts) == (3, 1, 0)
    assert batch.rows.get(line=4).data == {}
    assert not ImportedTransaction.objects.exists()
    url = f"/imports/{batch.pk}/"
    assert client.get(url + "?filter=errors").context["page"].paginator.count == 1
    assert (
        client.post(url + "confirm/", {"revision": 0}, follow=True).context["batch"].confirmed
        is False
    )
    result = client.post(url + "confirm/", {"revision": 0, "skip": 1}, follow=True)
    assert result.context["batch"].imported == 2
    assert not PreviewRow.objects.exists()
    assert client.post(url + "confirm/", {"revision": 0, "skip": 1}).status_code == 302
    assert ImportedTransaction.objects.count() == 2
    assert set(batch.operations.values_list("direction", flat=True)) == {"debit", "credit"}
    assert "synthetic" not in caplog.text
    assert client.get(url + "delete/").status_code == 200
    assert client.post(url + "delete/", {"delete": "preview"}).status_code == 400
    assert client.post(url + "delete/", {"delete": "confirmed"}).status_code == 302
    assert not ImportedTransaction.objects.exists()
    assert not ImportBatch.objects.exists()


def test_explicit_matches(client: Client, owner: User) -> None:
    identical = b"2024-02-29;Market;-2;\n"
    batch = start(owner, ROW * 2 + identical * 2)
    assert batch.conflicts == 4
    url = f"/imports/{batch.pk}/"
    assert client.get(url + "?filter=conflicts").context["page"].paginator.count == 4
    assert services.confirm(owner, batch.pk, 0, 0) is None
    assert (
        client.post(
            url + "choices/", {"revision": 0, "decision": "keep", "row_2": "skip"}
        ).status_code
        == 302
    )
    assert not services.decide(owner, batch.pk, 0, "skip", {})
    assert services.confirm(owner, batch.pk, 1, 1, "keep", {2: "keep"}) is None
    assert services.confirm(owner, batch.pk, 1, 1, "skip") is None
    assert services.confirm(owner, batch.pk, 0, 1) is None
    assert services.confirm(owner, batch.pk, 1, 1) == batch
    assert batch.operations.count() == 3
    assert batch.operations.values("dedup_key").distinct().count() == 3
    assert start(owner, ROW * 2 + identical * 2) == batch
    overlap = start(owner, identical + b"2024-02-28;Other;3;id01\n2024-01-02;New;10;unique\n")
    assert overlap.conflicts == 2
    assert services.decide(owner, overlap.pk, 0, "skip", {})
    assert services.confirm(owner, overlap.pk, 1, 2) == overlap
    assert overlap.operations.get().raw_description == "New"
    assert start(owner, ROW, "Another").conflicts == 0


def test_overlapping_confirmation(owner: User) -> None:
    first = start(owner)
    second = start(owner, ROW + b"2024-01-01;Other;20;\n")
    repeat = start(owner)
    assert services.confirm(owner, first.pk, 0, 0) == first
    assert services.confirm(owner, repeat.pk, 0, 0) == first
    assert services.confirm(owner, second.pk, 0, 0) is None
    second.refresh_from_db()
    assert second.conflicts == 1
    assert second.revision == 1
    assert services.decide(owner, second.pk, 1, "keep", {})
    assert services.confirm(owner, second.pk, 2, 0) == second
    assert ImportedTransaction.objects.count() == 3


def test_permissions_and_ttl(client: Client, owner: User) -> None:
    other = User.objects.create_user("another@example.test", email_verified_at=timezone.now())
    batch = start(other)
    url = f"/imports/{batch.pk}/"
    assert client.get(url).status_code == 404
    assert client.get(url + "delete/").status_code == 404
    for route in ["confirm/", "choices/", "delete/"]:
        assert client.post(url + route, {"revision": 0, "delete": "preview"}).status_code == 404
        if route != "delete/":
            assert client.get(url + route).status_code == 405
    assert services.confirm(other, batch.pk, 0, 0)
    assert client.get(url).status_code == 404
    assert start(owner).conflicts == 0
    expired = ImportBatch.objects.get(owner=owner)
    now = timezone.now()
    ImportBatch.objects.filter(pk=expired.pk).update(
        created_at=now - timedelta(hours=24), expires_at=now
    )
    assert client.get(f"/imports/{expired.pk}/").status_code == 404
    assert client.post(f"/imports/{expired.pk}/confirm/", {"revision": 0}).status_code == 404
    live = start(owner)
    call_command("run_jobs")
    assert not ImportBatch.objects.filter(pk=expired.pk).exists()
    assert PreviewRow.objects.get().batch == live
    assert ImportedTransaction.objects.get().owner == other
    services.remove(owner, live.pk, False)
    assert not PreviewRow.objects.exists()
    with pytest.raises(IntegrityError), transaction.atomic():
        ImportedTransaction.objects.filter(batch=batch).update(owner=owner)


def test_upload_guard(client: Client, owner: User) -> None:
    secure = Client(enforce_csrf_checks=True)
    secure.force_login(owner)
    assert secure.post("/imports/headers/", upload(HEADER + ROW)).status_code == 403
    oversized = client.post("/imports/headers/", upload(b"x" * (MAX_BYTES + 65537)))
    assert oversized.status_code == 413
    assert "no-store" in oversized["Cache-Control"]
    for content in [b"x" * (MAX_BYTES + 1), b"a;a;c", b"PK\x03\x04", b"\x00", b"\xff"]:
        response = client.post("/imports/headers/", upload(content))
        assert response.context["form"].errors
    assert (
        client.post("/imports/headers/", upload(HEADER + ROW), REMOTE_ADDR="192.0.2.1").status_code
        == 429
    )
    assert not ImportBatch.objects.exists()


def test_in_memory_and_owner_scope(client: Client, owner: User) -> None:
    data = (HEADER + ROW).ljust(MAX_BYTES, b" ")
    response = client.post("/imports/headers/", upload(data))
    file = response.wsgi_request.FILES["statement"]
    assert isinstance(file, InMemoryUploadedFile) and file.closed
    assert response.context["mapping"]
    assert not PreviewRow.objects.exists()
    other = User.objects.create_user("else@example.test", email_verified_at=timezone.now())
    batch = start(owner)
    assert services.confirm(owner, batch.pk, 0, 0)
    other_batch = start(other)
    assert not other_batch.conflicts
    assert services.confirm(other, other_batch.pk, 0, 0)
    assert ImportedTransaction.objects.count() == 2
    other.delete()
    assert ImportedTransaction.objects.get().owner == owner


def test_unmapped_fields_and_row_errors(client: Client, owner: User) -> None:
    content = HEADER + ROW + b"bad;width\n" + b"2024-01-01;Synthetic;-9.21;\n"
    response = client.post("/imports/headers/", upload(content))
    mapping = dict(
        date_column="0",
        description="1",
        amount="2",
        fixed="USD",
        direction="negative",
        date_format="iso",
        decimal=".",
        token=response.context["token"],
    )
    result = client.post("/imports/preview/", {**upload(content), **mapping}, follow=True)
    assert result.status_code == 200
    batch = ImportBatch.objects.get()
    assert batch.rows.get(line=3).errors == ["width"]
    assert batch.rows.get(line=2).data["external_id"] is None
    assert b"id01" not in result.content
    assert client.post(f"/imports/{batch.pk}/delete/", {"delete": "preview"}).status_code == 302
    assert not PreviewRow.objects.exists()


def test_preview_is_bound_to_owner(client: Client, owner: User) -> None:
    content = HEADER + ROW
    step = client.post("/imports/headers/", upload(content))
    other = User.objects.create_user("elsewhere@example.test", email_verified_at=timezone.now())
    client.force_login(other)
    response = client.post(
        "/imports/preview/",
        {
            **upload(content),
            "token": step.context["token"],
            "date_column": "0",
            "description": "1",
            "amount": "2",
            "external_id": "3",
            "fixed": "USD",
            "direction": "negative",
            "date_format": "iso",
            "decimal": ".",
        },
    )
    assert response.context["form"].non_field_errors()
    assert not ImportBatch.objects.exists()
    assert not PreviewRow.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmation(owner: User) -> None:
    batch = start(owner)
    ready = Barrier(2, timeout=15)

    def run(_: int) -> int:
        try:
            connection.ensure_connection()
            ready.wait()
            result = services.confirm(owner, batch.pk, 0, 0)
            assert result
            return result.imported
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, [0, 1])) == [1, 1]
    assert ImportedTransaction.objects.count() == 1


def test_large_import(owner: User) -> None:
    content = b"".join(f"2024-01-01;Synthetic {i};-12.40;id-{i}\n".encode() for i in range(20_000))
    before = perf_counter()
    batch = start(owner, content)
    assert services.confirm(owner, batch.pk, 0, 0)
    elapsed = perf_counter() - before
    assert batch.operations.count() == 20_000
    print(f"CSV 20k parse, preview and confirm {elapsed:.2f}s")
