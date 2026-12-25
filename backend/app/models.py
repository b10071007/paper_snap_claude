from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Paper(Base):
    """A summarized arXiv paper."""

    __tablename__ = "papers"

    id: Mapped[int] = mapped_column(primary_key=True)
    arxiv_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[list[str]] = mapped_column(JSON, default=list)
    abstract: Mapped[str] = mapped_column(Text, default="")
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    abs_url: Mapped[str] = mapped_column(String(255), default="")
    pdf_url: Mapped[str] = mapped_column(String(255), default="")

    # "latest" (daily newest AI paper) or "classic" (the 365 classics list)
    source: Mapped[str] = mapped_column(String(16), index=True)
    # Structured summary (see app.schemas.PaperSummary); None while not summarized.
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # "pdf" when Claude read the full PDF, "abstract" when only the abstract was available.
    content_source: Mapped[str] = mapped_column(String(16), default="pdf")
    summarizer_model: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )

    # From Semantic Scholar, refreshed daily. None until fetched, or when it doesn't know the paper.
    citation_count: Mapped[int | None] = mapped_column(Integer)
    influential_citation_count: Mapped[int | None] = mapped_column(Integer)
    citations_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Facebook Page post of this paper; None while not posted.
    fb_post_id: Mapped[str | None] = mapped_column(String(64))
    fb_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The post's three sections condensed by Claude (app.services.post_digest.PostDigest),
    # kept so a dry run, a failed post or a repost does not pay for it again.
    fb_digest: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Short-video storyboard written by Claude (app.services.video_script.VideoScript),
    # kept so rendering again does not pay for it again.
    video_script: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class ClassicPaper(Base):
    """One entry of the curated 365-classics reading list, seeded from data/classic_papers.json."""

    __tablename__ = "classic_papers"

    id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer, unique=True)  # 1..365, reading order
    title: Mapped[str] = mapped_column(Text)
    year: Mapped[int] = mapped_column(Integer)
    topic: Mapped[str] = mapped_column(String(64))
    # Resolved by title search on arXiv when the job reaches this entry.
    arxiv_id: Mapped[str | None] = mapped_column(String(32))
    # pending | done | not_found | failed
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobRun(Base):
    """Audit log of scheduled / manual job runs."""

    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str] = mapped_column(String(16), index=True)  # latest | classic | citations
    status: Mapped[str] = mapped_column(String(16))  # success | skipped | failed
    message: Mapped[str] = mapped_column(Text, default="")
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
