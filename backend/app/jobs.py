"""The two daily jobs. Each run summarizes at most one paper and records a JobRun."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import ClassicPaper, JobRun, Paper
from app.services import arxiv_client, citations, facebook
from app.services.arxiv_client import ArxivPaper
from app.services.post_digest import Digester, DigestError, get_digester
from app.services.summarizer import Summarizer, SummarizerError, get_summarizer
from app.services.video_script import ScriptError, ScriptWriter, VideoScript, get_script_writer

logger = logging.getLogger(__name__)

CLASSICS_PATH = Path(__file__).parent / "data" / "classic_papers.json"
MAX_CLASSIC_ATTEMPTS = 3


class JobError(Exception):
    pass


# ---------- seeding ----------


def seed_classics(session: Session, path: Path = CLASSICS_PATH) -> int:
    """Insert reading-list entries whose position is not in the DB yet. Returns rows added."""
    entries = json.loads(path.read_text(encoding="utf-8"))
    existing = set(session.scalars(select(ClassicPaper.position)))
    added = 0
    for e in entries:
        if e["position"] in existing:
            continue
        session.add(
            ClassicPaper(
                position=e["position"],
                title=e["title"],
                year=e["year"],
                topic=e["topic"],
                arxiv_id=e.get("arxiv_id"),
            )
        )
        added += 1
    session.commit()
    return added


# ---------- shared ----------


def _ran_today(session: Session, job: str, tz: str) -> bool:
    zone = ZoneInfo(tz)
    start_local = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_local.astimezone(UTC)
    count = session.scalar(
        select(func.count())
        .select_from(JobRun)
        .where(JobRun.job == job, JobRun.status == "success", JobRun.started_at >= start_utc)
    )
    return bool(count)


def _summarize_and_store(
    session: Session,
    paper: ArxivPaper,
    source: str,
    summarizer: Summarizer,
    settings: Settings,
) -> Paper:
    pdf = arxiv_client.download_pdf(paper.pdf_url, settings.max_pdf_bytes)
    summary = summarizer.summarize(paper, pdf)
    row = Paper(
        arxiv_id=paper.arxiv_id,
        title=paper.title,
        authors=paper.authors,
        abstract=paper.abstract,
        categories=paper.categories,
        published_at=paper.published_at,
        abs_url=paper.abs_url,
        pdf_url=paper.pdf_url,
        source=source,
        summary=summary.model_dump(),
        content_source="pdf" if pdf else "abstract",
        summarizer_model=summarizer.model_name,
    )
    session.add(row)
    session.flush()
    _update_citations(session, [row], settings, quiet=True)
    return row


def _run(session: Session, job: str, force: bool, settings: Settings, body) -> JobRun:
    run = JobRun(job=job, status="running", started_at=datetime.now(UTC))
    if not force and _ran_today(session, job, settings.scheduler_timezone):
        run.status, run.message = "skipped", "今天已經執行過"
        run.finished_at = datetime.now(UTC)
        session.add(run)
        session.commit()
        return run
    try:
        paper, message = body()
        run.status = "success" if paper else "skipped"
        run.paper_id = paper.id if paper else None
        run.message = message
    except (SummarizerError, JobError) as e:
        session.rollback()
        run.status, run.message = "failed", str(e)
    except Exception as e:  # network errors from arxiv etc.
        logger.exception("Job %s failed", job)
        session.rollback()
        run.status, run.message = "failed", f"{type(e).__name__}: {e}"
    run.finished_at = datetime.now(UTC)
    session.add(run)
    session.commit()
    logger.info("Job %s: %s %s", job, run.status, run.message)
    return run


# ---------- job 1: newest AI paper ----------


def run_latest_job(
    session: Session,
    summarizer: Summarizer | None = None,
    settings: Settings | None = None,
    force: bool = False,
) -> JobRun:
    settings = settings or get_settings()

    def body() -> tuple[Paper | None, str]:
        known = set(session.scalars(select(Paper.arxiv_id)))
        for candidate in arxiv_client.iter_latest(settings.arxiv_categories):
            if candidate.arxiv_id in known:
                continue
            row = _summarize_and_store(
                session, candidate, "latest", summarizer or get_summarizer(settings), settings
            )
            return row, f"{candidate.arxiv_id} {candidate.title}"
        return None, "最新論文都已經摘要過了"

    return _run(session, "latest", force, settings, body)


# ---------- job 2: the 365 classics, one per day ----------


def run_classic_job(
    session: Session,
    summarizer: Summarizer | None = None,
    settings: Settings | None = None,
    force: bool = False,
) -> JobRun:
    settings = settings or get_settings()

    def body() -> tuple[Paper | None, str]:
        entry = session.scalars(
            select(ClassicPaper)
            .where(ClassicPaper.status == "pending")
            .order_by(ClassicPaper.position)
            .limit(1)
        ).first()
        if entry is None:
            return None, "365 篇經典論文都已處理完"

        label = f"#{entry.position} {entry.title}"
        found = (
            arxiv_client.get_by_id(entry.arxiv_id)
            if entry.arxiv_id
            else arxiv_client.find_by_title(entry.title)
        )
        if found is None:
            entry.status, entry.error = "not_found", "arXiv 上找不到這篇"
            entry.processed_at = datetime.now(UTC)
            session.commit()
            raise JobError(f"{label}：arXiv 上找不到，已略過")
        entry.arxiv_id = found.arxiv_id

        existing = session.scalars(select(Paper).where(Paper.arxiv_id == found.arxiv_id)).first()
        try:
            row = existing or _summarize_and_store(
                session, found, "classic", summarizer or get_summarizer(settings), settings
            )
        except SummarizerError as e:
            session.rollback()
            entry.arxiv_id = found.arxiv_id
            entry.attempts += 1
            entry.error = str(e)
            if entry.attempts >= MAX_CLASSIC_ATTEMPTS:
                entry.status = "failed"
                entry.processed_at = datetime.now(UTC)
            session.commit()
            raise JobError(f"{label}：{e}（第 {entry.attempts} 次失敗）") from e

        entry.status, entry.error, entry.paper_id = "done", None, row.id
        entry.processed_at = datetime.now(UTC)
        return row, label

    return _run(session, "classic", force, settings, body)


# ---------- re-summarize ----------


def resummarize_paper(
    session: Session,
    paper_id: int,
    summarizer: Summarizer | None = None,
    settings: Settings | None = None,
) -> Paper:
    """Summarize a stored paper again (e.g. after a prompt change) and overwrite its summary.

    Uses the stored metadata, so only the PDF is fetched. Raises SummarizerError on failure,
    leaving the old summary in place.
    """
    settings = settings or get_settings()
    summarizer = summarizer or get_summarizer(settings)
    row = session.get(Paper, paper_id)
    if row is None:
        raise JobError(f"找不到論文 id={paper_id}")
    paper = ArxivPaper(
        arxiv_id=row.arxiv_id,
        title=row.title,
        authors=row.authors,
        abstract=row.abstract,
        categories=row.categories,
        published_at=row.published_at,
        abs_url=row.abs_url,
        pdf_url=row.pdf_url,
    )
    pdf = arxiv_client.download_pdf(row.pdf_url, settings.max_pdf_bytes)
    summary = summarizer.summarize(paper, pdf)
    row.summary = summary.model_dump()
    row.content_source = "pdf" if pdf else "abstract"
    row.summarizer_model = summarizer.model_name
    session.commit()
    return row


# ---------- citation counts ----------


def _update_citations(
    session: Session, papers: list[Paper], settings: Settings, quiet: bool = False
) -> int:
    """Store Semantic Scholar counts on the given papers; returns how many it knew.

    quiet=True (used right after summarizing) logs failures instead of raising, so a citation
    lookup never fails the summary job; the daily refresh fills the gap.
    """
    key = settings.semantic_scholar_api_key
    try:
        found = citations.fetch_citations(
            [p.arxiv_id for p in papers], key.get_secret_value() if key else None
        )
    except citations.CitationError as e:
        if not quiet:
            raise
        logger.warning("Citation lookup skipped: %s", e)
        return 0
    now = datetime.now(UTC)
    for p in papers:
        c = found.get(p.arxiv_id)
        p.citation_count = c.count if c else None
        p.influential_citation_count = c.influential if c else None
        p.citations_updated_at = now
    return len(found)


def refresh_citations(session: Session, settings: Settings | None = None) -> JobRun:
    """Refresh the citation counts of every stored paper. No Claude calls; safe to run anytime."""
    settings = settings or get_settings()
    run = JobRun(job="citations", status="running", started_at=datetime.now(UTC))
    papers = list(session.scalars(select(Paper)))
    try:
        known = _update_citations(session, papers, settings)
        run.status = "success" if papers else "skipped"
        run.message = (
            f"已更新 {len(papers)} 篇，其中 {known} 篇在 Semantic Scholar 有資料"
            if papers
            else "還沒有論文"
        )
    except citations.CitationError as e:
        session.rollback()
        run.status, run.message = "failed", str(e)
    run.finished_at = datetime.now(UTC)
    session.add(run)
    session.commit()
    logger.info("Job citations: %s %s", run.status, run.message)
    return run


# ---------- Facebook Page posts ----------


def paper_link(paper: Paper, settings: Settings) -> str:
    """Where a post sends readers: the site's paper page if SITE_URL is set, else arXiv."""
    if settings.site_url:
        return f"{settings.site_url.rstrip('/')}/papers/{paper.id}"
    return paper.abs_url or f"https://arxiv.org/abs/{paper.arxiv_id}"


PostSource = Literal["classic", "latest"]


def next_facebook_paper(session: Session, source: PostSource | None = None) -> Paper | None:
    """The next summarized paper not posted yet.

    source="classic": the reading-list classic with the lowest position.
    source="latest": the newest daily paper. None: the newest paper of either kind.
    """
    if source == "classic":
        query = (
            select(Paper)
            .join(ClassicPaper, ClassicPaper.paper_id == Paper.id)
            .where(Paper.fb_post_id.is_(None))
            .order_by(ClassicPaper.position)
        )
    else:
        query = select(Paper).where(Paper.fb_post_id.is_(None))
        if source == "latest":
            query = query.where(Paper.source == "latest")
        query = query.order_by(Paper.created_at.desc(), Paper.id.desc())
    # A None summary is stored as JSON null, not SQL NULL, so filter it here.
    return next((p for p in session.scalars(query) if p.summary), None)


def facebook_digest(
    session: Session, paper: Paper, settings: Settings, digester: Digester | None = None
) -> dict:
    """The post's sections: cached on the paper, else condensed by Claude and stored.

    A digest cached before the abstract section existed is written again.
    """
    if paper.fb_digest and paper.fb_digest.get("abstract"):
        return paper.fb_digest
    digester = digester or get_digester(settings)
    try:
        digest = digester.digest(paper.title, paper.summary or {}, paper.abstract or "")
    except DigestError as e:
        raise JobError(f"#{paper.id} {paper.title}：貼文濃縮失敗（{e}）") from e
    paper.fb_digest = digest.model_dump()
    session.commit()
    return paper.fb_digest


def paper_video_script(
    session: Session,
    paper: Paper,
    settings: Settings,
    writer: ScriptWriter | None = None,
    regenerate: bool = False,
) -> VideoScript:
    """The paper's short-video storyboard: cached on the paper, else written by Claude and kept."""
    if paper.video_script and not regenerate:
        # Scripts cached before hook_seconds existed had a fixed 2-second hook.
        return VideoScript.model_validate({"hook_seconds": 2, **paper.video_script})
    if not paper.summary:
        raise JobError(f"#{paper.id} {paper.title}：還沒有摘要，無法寫影片腳本")
    writer = writer or get_script_writer(settings)
    try:
        script = writer.write(paper.title, paper.summary, paper.abstract or "")
    except ScriptError as e:
        raise JobError(f"#{paper.id} {paper.title}：影片腳本產生失敗（{e}）") from e
    paper.video_script = script.model_dump()
    session.commit()
    return script


def build_facebook_post(
    session: Session, paper: Paper, settings: Settings, digester: Digester | None = None
) -> str:
    if paper.source == "classic":
        entry = session.scalars(
            select(ClassicPaper).where(ClassicPaper.paper_id == paper.id).limit(1)
        ).first()
        heading = f"365 經典論文 #{entry.position}" if entry else "經典論文"
        year = entry.year if entry else (paper.published_at.year if paper.published_at else None)
        title = f"{paper.title} ({year})" if year else paper.title
    else:
        heading, title = "每日最新 AI 論文", paper.title
    digest = facebook_digest(session, paper, settings, digester)
    keywords = (paper.summary or {}).get("keywords") or []
    return facebook.format_post(title, digest, paper_link(paper, settings), heading, keywords)


def run_facebook_job(
    session: Session,
    settings: Settings | None = None,
    paper_id: int | None = None,
    repost: bool = False,
    digester: Digester | None = None,
    source: PostSource | None = None,
) -> JobRun:
    """Post one paper to the Facebook Page: the given one, or the newest not posted yet.

    repost=True posts the given paper again even if it was posted before (e.g. after deleting
    a post that only Page admins could see) and records the new post id. The old post is left
    as is: delete it on Facebook yourself.
    """
    settings = settings or get_settings()

    def body() -> tuple[Paper | None, str]:
        if not settings.facebook_enabled:
            return (
                None,
                "未設定 FACEBOOK_WEBHOOK_URL 或 FACEBOOK_PAGE_ID / FACEBOOK_PAGE_TOKEN，略過",
            )
        if paper_id is None:
            paper = next_facebook_paper(session, source)
            if paper is None:
                kind = {"classic": "經典", "latest": "每日最新"}.get(source or "", "")
                return None, f"沒有尚未發佈的{kind}論文"
        else:
            paper = session.get(Paper, paper_id)
            if paper is None or paper.summary is None:
                raise JobError(f"找不到已摘要的論文 id={paper_id}")
            if paper.fb_post_id and not repost:
                raise JobError(f"#{paper_id} 已經發佈過（{paper.fb_post_id}），要重發請加 --repost")
        old_post_id = paper.fb_post_id
        message = build_facebook_post(session, paper, settings, digester)
        link = paper_link(paper, settings)
        try:
            if settings.facebook_webhook_url:
                post_id = facebook.publish_via_webhook(
                    settings.facebook_webhook_url.get_secret_value(), message, link
                )
            else:
                post_id = facebook.publish(
                    settings.facebook_page_id,
                    settings.facebook_page_token.get_secret_value(),
                    message,
                    link,
                    settings.facebook_graph_version,
                )
        except facebook.FacebookError as e:
            raise JobError(f"#{paper.id} {paper.title}：{e}") from e
        paper.fb_post_id, paper.fb_posted_at = post_id, datetime.now(UTC)
        replaced = f"，取代 {old_post_id}" if old_post_id else ""
        return paper, f"{paper.title}（{post_id}{replaced}）"

    # force: no once-a-day guard; the cron decides how often to post.
    return _run(session, "facebook", True, settings, body)
