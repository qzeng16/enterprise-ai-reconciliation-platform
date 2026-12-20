from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from app.api.dependencies_auth import Writer
from app.api.v1.documents import DatabaseSession
from app.api.v1.reconciliations import Limit, Offset
from app.models.job import ProcessingJob
from app.schemas.job import JobKind, JobRequest, JobResponse, JobStatus
from app.services.job_service import (
    JobConflict,
    JobNotFound,
    Publisher,
    dispatch_due,
    find_job,
    retry_failed,
    submit,
)
from app.tasks.celery_app import publish_job

router = APIRouter(prefix="/jobs", tags=["Jobs"])


def get_publisher() -> Publisher:
    return publish_job


PublishDependency = Annotated[Publisher, Depends(get_publisher)]


@router.post("", response_model=JobResponse, status_code=202)
def create_job(
    request: JobRequest,
    actor: Writer,
    db: DatabaseSession,
    publish: PublishDependency,
    response: Response,
):
    try:
        job, created = submit(db, request, actor_id=actor.id)
    except JobConflict as exc:
        db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc
    job_id = job.id
    dispatch_due(db, publish, job_id=job_id)
    if not created:
        response.status_code = 200
    return find_job(db, job_id)


@router.get("", response_model=list[JobResponse])
def list_jobs(
    db: DatabaseSession,
    status: JobStatus | None = None,
    kind: JobKind | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    stmt = select(ProcessingJob)
    if status is not None:
        stmt = stmt.where(ProcessingJob.status == status.value)
    if kind is not None:
        stmt = stmt.where(ProcessingJob.kind == kind.value)
    return db.scalars(
        stmt.order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()


@router.get("/{job_id}", response_model=JobResponse)
def get_job(job_id: UUID, db: DatabaseSession):
    try:
        return find_job(db, job_id)
    except JobNotFound as exc:
        raise HTTPException(404, detail=str(exc)) from exc


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=202)
def retry_job(
    job_id: UUID, db: DatabaseSession, publish: PublishDependency, actor: Writer
):
    try:
        retry_failed(db, job_id, actor_id=actor.id)
    except JobNotFound as exc:
        db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except JobConflict as exc:
        db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc
    dispatch_due(db, publish, job_id=job_id)
    return find_job(db, job_id)
