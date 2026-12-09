"""Standalone verification worker: ``python -m app.worker`` (add ``--once`` to drain and exit).

Use with DOCUVERIFY_VERIFICATION_WORKER=off on API processes to keep OCR out of the
API entirely. Several workers may run against the same database.
"""

import argparse
import logging
import signal

from app import audit
from app.config import get_settings
from app.database import create_database_engine
from app.storage import DocumentStore
from app.verification.jobs import Worker, run_pending


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DocuVerify verification worker")
    parser.add_argument("--once", action="store_true", help="Process queued jobs, then exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    engine = create_database_engine(settings)
    store = DocumentStore(settings.storage_dir, settings.storage_key, settings.environment)
    audit.configure(store.derive_key(b"docuverify-audit-mac"))
    try:
        if args.once:
            print(f"Processed {run_pending(engine, store, settings.tesseract_cmd, limit=10_000)} job(s)")
            return
        worker = Worker(engine, store, settings.tesseract_cmd)
        worker.start()
        stop = lambda *_: worker.stop()  # noqa: E731
        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
        worker._thread.join()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
