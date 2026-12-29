from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.notifications.models import EmailDelivery, JobRun


class Command(BaseCommand):
    help = "Check the last worker heartbeat and report exhausted email deliveries."

    def handle(self, *args: Any, **options: Any) -> None:
        last = JobRun.objects.filter(job_name="run_jobs").order_by("-pk").first()
        if last is None:
            raise CommandError("No worker run recorded")
        failed = EmailDelivery.objects.filter(state=EmailDelivery.State.FAILED).count()
        self.stdout.write(
            f"status={last.status} heartbeat={last.heartbeat_at.isoformat()} smtp_failed={failed}"
        )
        if last.status not in ("running", "success") or (
            timezone.now() - last.heartbeat_at > timedelta(minutes=3)
        ):
            raise CommandError("Worker failed or heartbeat expired")
