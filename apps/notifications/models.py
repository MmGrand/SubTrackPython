from uuid import uuid4

from django.db import models
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions.models import Subscription

OFFSETS = (1, 3, 7)


class ReminderPreference(models.Model):
    owner = models.OneToOneField(User, primary_key=True, on_delete=models.CASCADE)
    enabled_since = models.DateTimeField(null=True, default=timezone.now)
    email_since = models.DateTimeField(null=True)
    day_1 = models.DateTimeField(null=True, default=timezone.now)
    day_3 = models.DateTimeField(null=True)
    day_7 = models.DateTimeField(null=True)

    def __str__(self) -> str:
        return str(self.pk)

    @classmethod
    def for_owner(cls, owner: User) -> ReminderPreference:
        # A first visit or worker run must not reset the default activation time.
        return cls.objects.filter(owner=owner).first() or cls(
            owner=owner, enabled_since=owner.date_joined, day_1=owner.date_joined
        )

    @property
    def offsets(self) -> list[int]:
        return [days for days in OFFSETS if getattr(self, f"day_{days}") is not None]

    def configure(self, enabled: bool, email: bool, offsets: list[int]) -> None:
        now = timezone.now()
        self.enabled_since = (self.enabled_since or now) if enabled else None
        self.email_since = (self.email_since or now) if enabled and email else None
        for days in OFFSETS:
            field = f"day_{days}"
            setattr(self, field, (getattr(self, field) or now) if days in offsets else None)


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=[("trial", "trial"), ("payment", "payment")])
    event_key = models.CharField(max_length=64)
    due_date = models.DateField()
    offset = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "event_key"], name="unique_owner_reminder"),
            models.CheckConstraint(condition=models.Q(offset__in=OFFSETS), name="reminder_offset"),
        ]
        indexes = [models.Index(fields=["owner", "-created_at"])]

    def __str__(self) -> str:
        return str(self.pk)


class EmailDelivery(models.Model):
    class State(models.TextChoices):
        PENDING = "pending"
        SENDING = "sending"
        SENT = "sent"
        FAILED = "failed"
        CANCELED = "canceled"

    notification = models.OneToOneField(Notification, primary_key=True, on_delete=models.CASCADE)
    state = models.CharField(max_length=8, choices=State, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    provider_message_id = models.CharField(max_length=128, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["state", "next_attempt_at"]),
            models.Index(fields=["state", "lease_until"]),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class JobRun(models.Model):
    job_name = models.CharField(max_length=32, default="run_jobs")
    started_at = models.DateTimeField(default=timezone.now)
    heartbeat_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=12, default="running")
    summary = models.JSONField(default=dict)

    def __str__(self) -> str:
        return str(self.pk)
