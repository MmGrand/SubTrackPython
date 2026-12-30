from django.apps import AppConfig


class ImportsConfig(AppConfig):
    name = "apps.imports"

    def ready(self) -> None:
        from apps.core.management.commands.run_jobs import cleanup_expired

        from .services import cleanup

        cleanup_expired.connect(cleanup, dispatch_uid="imports.cleanup")
