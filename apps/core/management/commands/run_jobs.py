from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.dispatch import Signal
from django.http import Http404
from django.utils import timezone

from apps.notifications.delivery import claim, deliver
from apps.notifications.models import JobRun
from apps.notifications.scheduler import schedule
from apps.subscriptions.models import Subscription, SubscriptionStatus

# Session-level lock spans short commits and SMTP without a long-running transaction.
LOCK_ID = 0x535409
cleanup_expired = Signal()


def heartbeat(run: JobRun) -> None:
    now = timezone.now()
    if now - run.heartbeat_at >= timedelta(seconds=30):
        run.heartbeat_at = now
        run.save(update_fields=["heartbeat_at", "summary"])


def process(run: JobRun) -> None:
    counts = run.summary
    active = (
        Subscription.objects.filter(status=SubscriptionStatus.ACTIVE, archived_at__isnull=True)
        .select_related("owner__profile")
        .order_by("pk")
    )
    for item in active.iterator(chunk_size=200):
        heartbeat(run)
        try:
            counts["created"] += schedule(item.owner, item.pk)
        except Http404:
            continue
        counts["processed"] += 1
    # Import preview handlers will receive the inclusive UTC cutoff in ST-10.
    cleanup_expired.send(sender=JobRun, cutoff=timezone.now() - timedelta(hours=24))
    for _ in range(100):
        heartbeat(run)
        row = claim()
        if row is None:
            break
        outcome = deliver(row)
        counts[outcome] = counts.get(outcome, 0) + 1


class Command(BaseCommand):
    help = "Extend schedules, create reminders, clean up previews and deliver queued emails."

    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_ID])
            if not cursor.fetchone()[0]:
                self.stdout.write("Run already in progress")
                return
        try:
            JobRun.objects.filter(job_name="run_jobs", status="running").update(
                status="interrupted", completed_at=timezone.now()
            )
            run = JobRun.objects.create(
                started_at=timezone.now(),
                heartbeat_at=timezone.now(),
                summary={"processed": 0, "created": 0},
            )
            try:
                process(run)
            except Exception:
                run.status = "failed"
                raise CommandError("Job failed") from None
            else:
                run.status = "success"
            finally:
                run.completed_at = run.heartbeat_at = timezone.now()
                run.save(update_fields=["completed_at", "heartbeat_at", "status", "summary"])
            self.stdout.write(f"Subscriptions processed: {run.summary['processed']}")
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [LOCK_ID])
