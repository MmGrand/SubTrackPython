import json
import logging


class RequestMetadata(logging.Formatter):
    """Request targets, exception messages and CSRF failure reasons may contain private data."""

    def format(self, record: logging.LogRecord) -> str:
        request = getattr(record, "request", None)
        match = getattr(request, "resolver_match", None)
        error = record.exc_info[0] if record.exc_info else None
        return json.dumps(
            {
                "logger": record.name,
                "level": record.levelname,
                "status": getattr(record, "status_code", None),
                "request_id": getattr(request, "META", {}).get("SUBTRACK_REQUEST_ID"),
                "view": getattr(match, "view_name", None),
                "error": error.__name__ if error else None,
            }
        )
