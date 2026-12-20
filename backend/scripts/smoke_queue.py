"""Run a real Redis/Celery/PostgreSQL smoke test with temporary synthetic inputs.

No model API calls. The script owns and stops its isolated worker, and cleans
only the synthetic database rows and files it created.
"""

import argparse
import subprocess
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select, update

from app.db.session import SessionLocal
from app.integrations.storage.factory import storage
from app.models import Document
from app.models.job import ProcessingJob
from app.models.reconciliation import ReconciliationRun, ReconciliationSource
from app.schemas.document import DocumentType
from app.schemas.job import ReconcileJob
from app.services.document_service import DocumentService
from app.services.job_service import (
    claim,
    db_now,
    dispatch_due,
    find_job,
    finish,
    submit,
)
from app.tasks.celery_app import publish_job
from scripts.generate_synthetic_data import generate

FILES = [
    ("purchase_orders.csv", DocumentType.PURCHASE_ORDER),
    ("goods_receipts.csv", DocumentType.GOODS_RECEIPT),
    ("invoices.csv", DocumentType.INVOICE),
    ("resubmissions.csv", DocumentType.INVOICE),
]


def smoke(timeout: int, recover_expired_lease: bool = False) -> None:
    ids = []
    keys = []
    job_id = None
    worker = None
    stale_claim = None
    queue = f"reconciliation.smoke.{uuid4().hex}"
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        generate(directory)
        logfile = directory / "worker.log"
        try:
            with SessionLocal() as db:
                for filename, kind in FILES:
                    doc, _ = DocumentService(db, storage).upload(
                        filename, kind, (directory / filename).read_bytes()
                    )
                    ids.append(doc.id)
                    keys.append(doc.storage_key)
                job, created = submit(
                    db, ReconcileJob(kind="RECONCILE", document_ids=ids)
                )
                assert created
                job_id = job.id
                if recover_expired_lease:
                    # Simulate a lost worker after claiming only this synthetic
                    # job. Advance its lease, not the global clock or other jobs.
                    stale_claim = claim(db, job_id)
                    assert stale_claim is not None
                    db.execute(
                        update(ProcessingJob)
                        .where(ProcessingJob.id == job_id)
                        .values(lease_until=db_now(db) - timedelta(seconds=1))
                    )
                    db.commit()
                    print("FAULT INJECTED: synthetic worker lease expired")
                sent, failed = dispatch_due(
                    db, lambda jid: publish_job(jid, queue=queue), job_id=job_id
                )
                assert (sent, failed) == (1, 0), "Could not publish to the Redis broker"

            # The message is already in Redis before the worker starts.
            with logfile.open("wb") as log:
                worker = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "celery",
                        "-A",
                        "app.tasks.celery_app:celery_app",
                        "worker",
                        "--pool=solo",
                        "--concurrency=1",
                        "--queues",
                        queue,
                        "--hostname",
                        f"{queue}@%h",
                        "--loglevel=INFO",
                        "--without-gossip",
                        "--without-mingle",
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if worker.poll() is not None:
                        raise RuntimeError("Smoke worker exited unexpectedly")
                    with SessionLocal() as db:
                        job = find_job(db, job_id)
                        if job.status == "SUCCEEDED":
                            run = db.get_one(
                                ReconciliationRun, job.result["resource_id"]
                            )
                            assert (
                                run.invoice_count,
                                run.matched_count,
                                run.anomaly_count,
                            ) == (13, 6, 7)
                            if stale_claim is not None:
                                assert job.total_attempts == 2
                                assert not finish(
                                    db, stale_claim, error=("TEST", "stale worker")
                                ), "Stale worker must be fenced"
                                print(
                                    "LEASE RECOVERY PASSED: 2 attempts; "
                                    "stale worker fenced"
                                )
                            print(
                                "REAL QUEUE SMOKE PASSED: Redis > Celery > PostgreSQL "
                                "(13 invoices, 6 matched, 7 anomalies)"
                            )
                            return
                        if job.status == "FAILED":
                            raise RuntimeError(f"Smoke job failed: {job.error_code}")
                    time.sleep(0.5)
                raise RuntimeError("Timed out waiting for the smoke job")
        except Exception:
            if logfile.exists():
                print(logfile.read_text(errors="replace")[-4000:], file=sys.stderr)
            raise
        finally:
            if worker is not None and worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait(timeout=10)
            # Delete only resources derived from the known test document IDs.
            with SessionLocal() as db:
                if job_id is not None:
                    db.execute(delete(ProcessingJob).where(ProcessingJob.id == job_id))
                if ids:
                    runs = select(ReconciliationSource.run_id).where(
                        ReconciliationSource.document_id.in_(ids)
                    )
                    db.execute(
                        delete(ReconciliationRun).where(ReconciliationRun.id.in_(runs))
                    )
                    db.execute(delete(Document).where(Document.id.in_(ids)))
                db.commit()
            for key in keys:
                storage.delete(key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--recover-expired-lease", action="store_true")
    args = parser.parse_args()
    smoke(args.timeout, args.recover_expired_lease)
