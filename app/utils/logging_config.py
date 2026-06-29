"""Root logging configuration.

Called once from `app.main` at import time so application loggers
(`logging.getLogger(__name__)`) actually emit to stdout/stderr where
Docker / uvicorn can pick them up.
"""
import logging
import os
import sys

_CONFIGURED = False


def configure_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return

    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    root = logging.getLogger()
    # If uvicorn / something already attached handlers, just align the level
    # and add ours only if none stream to stdout.
    has_stream = any(isinstance(h, logging.StreamHandler) for h in root.handlers)
    if not has_stream:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s [%(name)s] %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
        )
        root.addHandler(handler)
    root.setLevel(level)

    # Quiet down very chatty libs unless explicitly overridden.
    for noisy in ("botocore", "urllib3", "asyncio"):
        logging.getLogger(noisy).setLevel(
            os.getenv(f"LOG_LEVEL_{noisy.upper()}", "WARNING")
        )

    _CONFIGURED = True
