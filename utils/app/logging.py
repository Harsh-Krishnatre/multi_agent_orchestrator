"""Application logging setup — rotating file handler with timestamp segments."""

from __future__ import annotations

import logging
import logging.handlers
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path

__all__ = ["configure_logging", "close_logging"]

# ---------------------------------------------------------------------------
# Config (overridable via env)
# ---------------------------------------------------------------------------

LOG_MAX_BYTES: int = int(os.getenv("LOG_MAX_BYTES", str(10 * 1024 * 1024)))  # 10 MB
LOG_RETENTION_DAYS: int = int(os.getenv("LOG_RETENTION_DAYS", "10"))
LOG_FORMAT: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _next_midnight(dt: datetime) -> datetime:
    return (dt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def _purge_old_logs(logs_dir: Path, retention_days: int) -> None:
    cutoff = datetime.now() - timedelta(days=retention_days)
    for f in logs_dir.glob("*.log"):
        if f.name == ".gitkeep":
            continue
        try:
            file_start = datetime.strptime(f.name[:19], "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            continue
        if file_start < cutoff:
            try:
                f.unlink()
            except Exception:
                pass


def _seal_segment(src: Path, start: datetime, end: datetime) -> None:
    final = src.parent / f"{start.strftime('%Y-%m-%d_%H-%M-%S')}__{end.strftime('%Y-%m-%d_%H-%M-%S')}.log"
    try:
        shutil.move(str(src), str(final))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------

class _RotatingHandler(logging.handlers.RotatingFileHandler):
    """Size- and midnight-rotating handler that names segments with timestamps."""

    def __init__(self, logs_dir: Path, max_bytes: int, retention_days: int, formatter: logging.Formatter):
        self._logs_dir = logs_dir
        self._retention_days = retention_days
        self._seg_start = datetime.now()
        self._rollover_at = _next_midnight(self._seg_start)
        path = logs_dir / f"{self._seg_start.strftime('%Y-%m-%d_%H-%M-%S')}.log"
        super().__init__(str(path), maxBytes=max_bytes, backupCount=0, encoding="utf-8", delay=False)
        self.setFormatter(formatter)

    def shouldRollover(self, record: logging.LogRecord) -> int:
        if datetime.now() >= self._rollover_at:
            return 1
        return super().shouldRollover(record)

    def doRollover(self) -> None:  # type: ignore[override]
        if self.stream:
            self.stream.close()
            self.stream = None  # type: ignore[assignment]

        end = datetime.now()
        _seal_segment(Path(self.baseFilename), self._seg_start, end)

        self._seg_start = end
        self._rollover_at = _next_midnight(end)
        self.baseFilename = str(self._logs_dir / f"{end.strftime('%Y-%m-%d_%H-%M-%S')}.log")
        self.stream = self._open()

        _purge_old_logs(self._logs_dir, self._retention_days)

    def seal(self) -> None:
        if self.stream:
            self.stream.flush()
        _seal_segment(Path(self.baseFilename), self._seg_start, datetime.now())
        if self.stream:
            self.stream.close()
            self.stream = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_handler: _RotatingHandler | None = None


def configure_logging(logs_dir: Path | None = None) -> logging.Logger:
    """Set up the root logger (console + rotating file). Call once at startup."""
    global _handler

    if logs_dir is None:
        # Repo root is two levels up from utils/app/
        logs_dir = Path(__file__).parent.parent.parent / "logs"
    try:
        logs_dir.mkdir(exist_ok=True)
    except PermissionError as exc:
        # Fall back to a temp dir if the repo logs/ is not writable
        import tempfile
        logs_dir = Path(tempfile.gettempdir()) / "bolt_v2_agent_logs"
        logs_dir.mkdir(exist_ok=True)
        logging.getLogger().warning("Cannot write logs to original path (%s), using %s instead", exc, logs_dir)
    _purge_old_logs(logs_dir, LOG_RETENTION_DAYS)

    formatter = logging.Formatter(LOG_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(console)

    try:
        _handler = _RotatingHandler(logs_dir, LOG_MAX_BYTES, LOG_RETENTION_DAYS, formatter)
        root.addHandler(_handler)
    except PermissionError as exc:
        root.warning("File logging disabled — cannot write to %s: %s", logs_dir, exc)

    return logging.getLogger("app")


def close_logging() -> None:
    """Seal the open log segment. Call once at shutdown."""
    if _handler is not None:
        _handler.seal()
