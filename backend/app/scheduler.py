"""In-process cron scheduler (APScheduler). Runs inside the API process when enabled."""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import Settings
from app.db import get_sessionmaker
from app.jobs import refresh_citations, run_classic_job, run_facebook_job, run_latest_job

logger = logging.getLogger(__name__)


def _latest() -> None:
    with get_sessionmaker()() as session:
        run_latest_job(session)


def _classic() -> None:
    with get_sessionmaker()() as session:
        run_classic_job(session)


def _citations() -> None:
    with get_sessionmaker()() as session:
        refresh_citations(session)


def _facebook_classic() -> None:
    with get_sessionmaker()() as session:
        run_facebook_job(session, source="classic")


def _facebook_latest() -> None:
    with get_sessionmaker()() as session:
        run_facebook_job(session, source="latest")


def create_scheduler(settings: Settings) -> BackgroundScheduler:
    tz = settings.scheduler_timezone
    scheduler = BackgroundScheduler(timezone=tz)
    # coalesce + misfire grace: if the machine was asleep at the scheduled time, run once on wake.
    opts = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 6 * 3600}
    scheduler.add_job(
        _latest,
        CronTrigger.from_crontab(settings.latest_job_cron, timezone=tz),
        id="latest",
        **opts,
    )
    scheduler.add_job(
        _classic,
        CronTrigger.from_crontab(settings.classic_job_cron, timezone=tz),
        id="classic",
        **opts,
    )
    scheduler.add_job(
        _citations,
        CronTrigger.from_crontab(settings.citations_job_cron, timezone=tz),
        id="citations",
        **opts,
    )
    if settings.facebook_enabled:
        scheduler.add_job(
            _facebook_classic,
            CronTrigger.from_crontab(settings.facebook_classic_cron, timezone=tz),
            id="facebook_classic",
            **opts,
        )
        scheduler.add_job(
            _facebook_latest,
            CronTrigger.from_crontab(settings.facebook_latest_cron, timezone=tz),
            id="facebook_latest",
            **opts,
        )
    return scheduler
