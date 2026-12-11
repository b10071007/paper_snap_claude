import httpx
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from app.db import init_db
from app.jobs import refresh_citations, run_latest_job
from app.models import Paper
from app.services import arxiv_client, citations
from app.services.citations import CitationError, Citations
from tests.conftest import make_paper

# The real function: conftest's autouse no_network fixture replaces the module attribute.
real_fetch = citations.fetch_citations


def _paper(session, arxiv_id):
    p = Paper(arxiv_id=arxiv_id, title=arxiv_id, source="classic", summary=None)
    session.add(p)
    session.commit()
    return p


def test_refresh_stores_counts_and_clears_unknown(session, settings, monkeypatch):
    known, unknown = _paper(session, "1301.3781"), _paper(session, "2612.00001")
    unknown.citation_count = 5  # stale value: Semantic Scholar no longer knows the paper
    session.commit()
    seen = {}

    def fake(ids, api_key=None):
        seen["ids"] = ids
        return {"1301.3781": Citations(count=36553, influential=4670)}

    monkeypatch.setattr(citations, "fetch_citations", fake)

    run = refresh_citations(session, settings)

    assert run.job == "citations" and run.status == "success"
    assert sorted(seen["ids"]) == ["1301.3781", "2612.00001"]
    assert (known.citation_count, known.influential_citation_count) == (36553, 4670)
    assert unknown.citation_count is None
    assert known.citations_updated_at is not None


def test_refresh_failure_keeps_old_counts(session, settings, monkeypatch):
    p = _paper(session, "1301.3781")
    p.citation_count = 100
    session.commit()

    def boom(ids, api_key=None):
        raise CitationError("rate limited")

    monkeypatch.setattr(citations, "fetch_citations", boom)

    run = refresh_citations(session, settings)

    assert run.status == "failed"
    assert session.get(Paper, p.id).citation_count == 100


def test_new_paper_gets_counts_but_lookup_failure_never_fails_the_job(
    session, summarizer, settings, monkeypatch
):
    monkeypatch.setattr(
        arxiv_client, "iter_latest", lambda cats, limit=50: iter([make_paper("2501.00001")])
    )
    monkeypatch.setattr(
        citations, "fetch_citations", lambda ids, api_key=None: {"2501.00001": Citations(3, 1)}
    )
    run = run_latest_job(session, summarizer, settings)
    assert run.status == "success"
    assert session.get(Paper, run.paper_id).citation_count == 3

    def boom(ids, api_key=None):
        raise CitationError("down")

    monkeypatch.setattr(citations, "fetch_citations", boom)
    monkeypatch.setattr(
        arxiv_client, "iter_latest", lambda cats, limit=50: iter([make_paper("2501.00002")])
    )
    run = run_latest_job(session, summarizer, settings, force=True)
    assert run.status == "success"
    assert session.get(Paper, run.paper_id).citation_count is None


def test_fetch_parses_batches_nulls_and_retries(monkeypatch):
    calls = []

    def fake_post(url, params, json, headers, timeout):
        calls.append(json["ids"])
        if len(calls) == 1:
            return httpx.Response(429)
        return httpx.Response(
            200, json=[{"citationCount": 7, "influentialCitationCount": None}, None]
        )

    monkeypatch.setattr(citations.httpx, "post", fake_post)
    monkeypatch.setattr(citations.time, "sleep", lambda s: None)

    found = real_fetch(["1207.0580", "2612.99999"], api_key="k")

    assert calls == [["arXiv:1207.0580", "arXiv:2612.99999"]] * 2  # retried after the 429
    assert found == {"1207.0580": Citations(count=7, influential=0)}


def test_fetch_gives_up_on_client_errors(monkeypatch):
    monkeypatch.setattr(citations.httpx, "post", lambda *a, **k: httpx.Response(400))
    monkeypatch.setattr(citations.time, "sleep", lambda s: pytest.fail("should not retry"))
    with pytest.raises(CitationError):
        real_fetch(["1207.0580"])


def test_init_db_adds_new_columns_to_an_existing_table():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:  # the papers table as it was before citation columns existed
        conn.execute(
            text(
                "CREATE TABLE papers (id INTEGER PRIMARY KEY, arxiv_id VARCHAR(32), "
                "title TEXT, authors JSON, abstract TEXT, categories JSON, "
                "published_at DATETIME, abs_url VARCHAR(255), pdf_url VARCHAR(255), "
                "source VARCHAR(16), summary JSON, content_source VARCHAR(16), "
                "summarizer_model VARCHAR(64), created_at DATETIME)"
            )
        )
        conn.execute(text("INSERT INTO papers (id, arxiv_id, title) VALUES (1, 'x', 'kept')"))

    init_db(engine)

    columns = {c["name"] for c in inspect(engine).get_columns("papers")}
    assert {"citation_count", "influential_citation_count", "citations_updated_at"} <= columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT title FROM papers")).scalar() == "kept"
