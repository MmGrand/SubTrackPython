import logging
import re


class RedactAccountLinks(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        record.msg = re.sub(
            r"/accounts/(verify|reset)/[^\s?\"]+", r"/accounts/\1/[redacted]/", message
        )
        record.args = ()
        return True
