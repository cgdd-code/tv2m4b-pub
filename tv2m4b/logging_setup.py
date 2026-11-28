"""Einrichtung des Loggings in eine rotierende Logdatei im (konfigurierbaren) Logordner."""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

LOG_FILE_NAME = "tv2m4b.log"
_FORMAT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"

_file_handler: logging.Handler | None = None


def setup_logging(log_dir: Path, level: int = logging.INFO) -> Path:
    """Logging (neu) konfigurieren. Kann bei geänderter Einstellung erneut aufgerufen werden.

    :return: Pfad der Logdatei
    """
    global _file_handler
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / LOG_FILE_NAME
    root = logging.getLogger()
    root.setLevel(level)
    if _file_handler is not None:
        root.removeHandler(_file_handler)
        _file_handler.close()
    # 5 Dateien à 2 MB – genug für die Fehlersuche, ohne die Platte zu füllen.
    _file_handler = logging.handlers.RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    _file_handler.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(_file_handler)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler) for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(console)
    # Sehr gesprächige Bibliotheken leiser stellen.
    for noisy in ("httpx", "httpcore", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_file


def current_log_file() -> Path | None:
    """Pfad der aktiven Logdatei (für die Log-Ansicht in der GUI)."""
    if isinstance(_file_handler, logging.FileHandler):
        return Path(_file_handler.baseFilename)
    return None
