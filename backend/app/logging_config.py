import logging
from logging.handlers import RotatingFileHandler

from app.config import Settings

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
NOISY = ("httpx", "httpcore", "websockets", "uvicorn.access", "asyncio")
_HANDLER_MARK = "_sealanelog"
LOG_FILE_BYTES = 5_000_000
LOG_FILE_BACKUPS = 3


def configure_logging(settings: Settings) -> None:
    """Send WARNING and above to stderr and a size-capped rotating file.

    Clears any earlier ``logging.disable`` and mutes chatty third-party loggers, which
    could otherwise log request URLs and headers at DEBUG. Safe to call repeatedly.
    """
    logging.disable(logging.NOTSET)
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_MARK, False)]:
        root.removeHandler(handler)
        handler.close()
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if settings.log_path:
        try:
            settings.log_path.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(
                RotatingFileHandler(
                    settings.log_path, maxBytes=LOG_FILE_BYTES, backupCount=LOG_FILE_BACKUPS,
                )
            )
        except OSError:
            logging.getLogger(__name__).warning("Log file unavailable; using stderr only")
    for handler in handlers:
        handler.setFormatter(logging.Formatter(FORMAT))
        setattr(handler, _HANDLER_MARK, True)
        root.addHandler(handler)
    root.setLevel(logging.WARNING)
    # The Silver/Gold job logs one summary per run at INFO; keep it visible.
    logging.getLogger("app.db.gold").setLevel(logging.INFO)
    # The Open Waters welcome frame (tier and limits) is logged once per connection at INFO.
    logging.getLogger("app.ingestion.openwaters").setLevel(logging.INFO)
    for name in NOISY:
        logging.getLogger(name).setLevel(logging.ERROR)
