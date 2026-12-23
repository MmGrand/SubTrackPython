from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import OperationalError


@pytest.mark.django_db
def test_run_jobs_noop() -> None:
    output = StringIO()
    call_command("run_jobs", stdout=output)
    assert "database reachable; jobs not configured" in output.getvalue()


def test_worker_retries_database_error(caplog: pytest.LogCaptureFixture) -> None:
    command = "apps.core.management.commands.worker"
    with (
        patch(f"{command}.close_old_connections"),
        patch(f"{command}.call_command", side_effect=[OperationalError("private"), None]) as run,
        patch(f"{command}.time.sleep", side_effect=[None, KeyboardInterrupt]) as sleep,
    ):
        call_command("worker")
    assert run.call_count == 2
    run.assert_called_with("run_jobs")
    assert sleep.call_count == 2
    sleep.assert_called_with(60)
    assert "database unavailable" in caplog.text
    assert "private" not in caplog.text
