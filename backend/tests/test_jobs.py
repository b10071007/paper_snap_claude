import json

import pytest
from sqlalchemy import select

from app.jobs import (
    CLASSICS_PATH,
    JobError,
    resummarize_paper,
    run_classic_job,
    run_latest_job,
    seed_classics,
)
from app.models import ClassicPaper, Paper
from app.services import arxiv_client
from app.services.summarizer import SummarizerError
from tests.conftest import make_paper


def test_classics_list_has_365_unique_entries():
    entries = json.loads(CLASSICS_PATH.read_text(encoding="utf-8"))
    assert len(entries) == 365
    assert [e["position"] for e in entries] == list(range(1, 366))
    titles = [arxiv_client.normalize_title(e["title"]) for e in entries]
    assert len(set(titles)) == 365


def test_seed_is_idempotent(session):
    assert seed_classics(session) == 365
    assert seed_classics(session) == 0


def test_latest_job_picks_newest_unseen_paper(session, summarizer, settings, monkeypatch):
    session.add(Paper(arxiv_id="2501.00002", title="old", source="latest", summary=None))
    session.commit()
    monkeypatch.setattr(
        arxiv_client,
        "iter_latest",
        lambda cats, limit=50: iter([make_paper("2501.00002"), make_paper("2501.00001", "New")]),
    )

    run = run_latest_job(session, summarizer, settings)

    assert run.status == "success"
    paper = session.get(Paper, run.paper_id)
    assert paper.arxiv_id == "2501.00001"
    assert paper.source == "latest"
    assert paper.summary["tldr"].startswith("[mock]")
    assert paper.content_source == "pdf"


def test_latest_job_runs_once_per_day_unless_forced(session, summarizer, settings, monkeypatch):
    ids = iter(["1", "2", "3"])
    monkeypatch.setattr(
        arxiv_client,
        "iter_latest",
        lambda cats, limit=50: iter([make_paper(f"2501.0000{next(ids)}")]),
    )
    assert run_latest_job(session, summarizer, settings).status == "success"
    assert run_latest_job(session, summarizer, settings).status == "skipped"
    assert run_latest_job(session, summarizer, settings, force=True).status == "success"


def test_latest_job_uses_abstract_when_pdf_unavailable(session, summarizer, settings, monkeypatch):
    monkeypatch.setattr(arxiv_client, "iter_latest", lambda c, limit=50: iter([make_paper("1")]))
    monkeypatch.setattr(arxiv_client, "download_pdf", lambda url, max_bytes: None)
    run = run_latest_job(session, summarizer, settings)
    assert session.get(Paper, run.paper_id).content_source == "abstract"


def test_classic_job_goes_through_list_in_order(session, summarizer, settings, monkeypatch):
    seed_classics(session)
    monkeypatch.setattr(arxiv_client, "find_by_title", lambda t: make_paper("9999.00001", t))

    run = run_classic_job(session, summarizer, settings)

    assert run.status == "success"
    first = session.scalars(select(ClassicPaper).where(ClassicPaper.position == 1)).one()
    assert first.status == "done"
    assert first.arxiv_id == "9999.00001"
    assert session.get(Paper, first.paper_id).source == "classic"


def test_classic_job_marks_not_found_and_moves_on(session, summarizer, settings):
    seed_classics(session)
    run = run_classic_job(session, summarizer, settings)  # find_by_title stub returns None
    assert run.status == "failed"
    first = session.scalars(select(ClassicPaper).where(ClassicPaper.position == 1)).one()
    assert first.status == "not_found"


def test_classic_job_retries_then_gives_up(session, settings, monkeypatch):
    seed_classics(session)
    monkeypatch.setattr(arxiv_client, "find_by_title", lambda t: make_paper("9999.00001", t))
    # Retries look the paper up by the arXiv id saved on the first attempt.
    monkeypatch.setattr(arxiv_client, "get_by_id", lambda i: make_paper(i))

    class Failing:
        model_name = "failing"

        def summarize(self, paper, pdf):
            raise SummarizerError("boom")

    for attempt in range(1, 4):
        run = run_classic_job(session, Failing(), settings, force=True)
        assert run.status == "failed"
        first = session.scalars(select(ClassicPaper).where(ClassicPaper.position == 1)).one()
        assert first.attempts == attempt
    assert first.status == "failed"
    assert session.scalar(select(Paper).limit(1)) is None


def test_resummarize_overwrites_summary_and_keeps_old_on_failure(
    session, summarizer, settings, monkeypatch
):
    session.add(
        Paper(
            arxiv_id="2501.00001",
            title="T",
            source="latest",
            summary={"tldr": "old"},
            authors=[],
            categories=[],
            abstract="Abs.",
            pdf_url="u",
            abs_url="u",
        )
    )
    session.commit()
    row = session.scalars(select(Paper)).one()

    resummarize_paper(session, row.id, summarizer, settings)
    assert row.summary["tldr"].startswith("[mock]")
    assert row.content_source == "pdf"

    class Failing:
        model_name = "x"

        def summarize(self, paper, pdf):
            raise SummarizerError("boom")

    before = dict(row.summary)
    with pytest.raises(SummarizerError):
        resummarize_paper(session, row.id, Failing(), settings)
    session.rollback()
    assert session.get(Paper, row.id).summary == before

    with pytest.raises(JobError):
        resummarize_paper(session, 999, summarizer, settings)
