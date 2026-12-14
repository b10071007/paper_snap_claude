from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.jobs import refresh_citations, run_classic_job, run_facebook_job, run_latest_job
from app.models import ClassicPaper, JobRun
from app.schemas import JobRunOut

router = APIRouter(tags=["jobs"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/jobs/runs", response_model=list[JobRunOut])
def list_runs(session: SessionDep, limit: int = 50) -> list[JobRun]:
    return list(session.scalars(select(JobRun).order_by(JobRun.id.desc()).limit(min(limit, 200))))


@router.post("/jobs/{job}/run", response_model=JobRunOut)
def trigger_job(
    job: Literal["latest", "classic", "citations", "facebook"], session: SessionDep
) -> JobRun:
    """Run a job now, even if it already ran today. Blocks until it finishes."""
    if job == "citations":
        return refresh_citations(session)
    if job == "facebook":
        return run_facebook_job(session)
    runner = run_latest_job if job == "latest" else run_classic_job
    return runner(session, force=True)


@router.post("/classics/{position}/retry", status_code=204)
def retry_classic(position: int, session: SessionDep) -> None:
    """Put a failed / not-found classic back in the queue."""
    entry = session.scalars(select(ClassicPaper).where(ClassicPaper.position == position)).first()
    if entry is None:
        raise HTTPException(404, "Classic entry not found")
    if entry.status == "done":
        raise HTTPException(409, "Already done")
    entry.status, entry.error, entry.attempts = "pending", None, 0
    session.commit()
