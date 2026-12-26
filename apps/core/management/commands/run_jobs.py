from typing import Any

from django.core.management.base import BaseCommand
from django.http import Http404

from apps.subscriptions.models import Subscription, SubscriptionStatus
from apps.subscriptions.services import materialize


class Command(BaseCommand):
    help = "Extend active billing schedules through local today + 366 days."

    def handle(self, *args: Any, **options: Any) -> None:
        active = (
            Subscription.objects.filter(status=SubscriptionStatus.ACTIVE, archived_at__isnull=True)
            .select_related("owner__profile")
            .order_by("pk")
        )
        processed = 0
        for item in active.iterator(chunk_size=200):
            try:
                materialize(item.owner, item.pk)
            except Http404:
                # The owner or subscription was deleted after enumeration.
                continue
            processed += 1
        self.stdout.write(f"Subscriptions processed: {processed}")
