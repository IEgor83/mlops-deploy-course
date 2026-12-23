"""Единая настройка логирования для компонентов проекта."""

from __future__ import annotations

import logging
import os
import sys
from contextvars import ContextVar

request_id_context: ContextVar[str] = ContextVar(
    "request_id",
    default="-",
)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_context.get()
        return True


def setup_logging(level: str | None = None) -> logging.Logger:
    level = level or os.getenv("LOG_LEVEL", "INFO")

    logging.basicConfig(
        level=level,
        format=("%(asctime)s %(levelname)-8s %(name)s " "| request_id=%(request_id)s | %(message)s"),
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )

    for handler in logging.getLogger().handlers:
        handler.addFilter(RequestIdFilter())

    return logging.getLogger("mlops")
