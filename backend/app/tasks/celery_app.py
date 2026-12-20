from uuid import UUID

from celery import Celery
from celery.signals import worker_process_init

from app.core.queue_config import TASK_HARD_LIMIT, VISIBILITY_SECONDS, queue_settings
from app.db.session import SessionLocal, engine
from app.integrations.llm.provider import build_provider
from app.integrations.storage.factory import storage
from app.tasks.worker import execute_job

TASK_NAME = "reconciliation.execute_job"

celery_app = Celery("reconciliation", broker=queue_settings.redis_url)
celery_app.conf.update(
    task_default_queue=queue_settings.queue_name,
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=TASK_HARD_LIMIT,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=3,
    broker_transport_options={
        "visibility_timeout": VISIBILITY_SECONDS,
        "max_retries": 1,
        "socket_connect_timeout": 3,
        "socket_timeout": 3,
    },
    enable_utc=True,
)


@worker_process_init.connect
def reset_inherited_connections(**kwargs):
    engine.dispose(close=False)


@celery_app.task(name=TASK_NAME)
def process_job(job_id: str) -> None:
    execute_job(UUID(job_id), SessionLocal, storage, build_provider)


def publish_job(job_id: UUID, *, queue: str | None = None) -> None:
    celery_app.send_task(
        TASK_NAME,
        args=[str(job_id)],
        queue=queue or queue_settings.queue_name,
        retry=False,
    )
