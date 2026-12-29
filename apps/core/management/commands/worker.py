import logging
import time
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Call run_jobs every 60 seconds."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            while True:
                close_old_connections()
                try:
                    call_command("run_jobs")
                except DatabaseError:
                    logger.error("worker: database unavailable")
                except CommandError:
                    logger.error("worker: job failed")
                finally:
                    close_old_connections()
                time.sleep(60)
        except KeyboardInterrupt:
            return
