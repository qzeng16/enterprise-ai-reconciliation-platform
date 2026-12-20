"""Repair missed publications and retry due or expired jobs."""

import argparse
import time

from app.core.observability import event
from app.core.queue_config import queue_settings
from app.db.session import SessionLocal
from app.services.job_service import dispatch_due
from app.tasks.celery_app import publish_job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            with SessionLocal() as db:
                sent, failed = dispatch_due(db, publish_job)
            if sent or failed:
                event("dispatch_cycle", sent=sent, failed=failed)
        except Exception as exc:
            event("dispatcher_error", error_type=type(exc).__name__)
            if not args.watch:
                raise SystemExit(1) from exc
        if not args.watch:
            return
        time.sleep(queue_settings.job_poll_seconds)


if __name__ == "__main__":
    main()
