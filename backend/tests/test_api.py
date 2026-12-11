import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.jobs import seed_classics
from app.main import app
from app.models import Paper


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    # No `with`: skip the lifespan (real DB + scheduler).
    yield TestClient(app)
    app.dependency_overrides.clear()


def _add(session, arxiv_id, source, title="Paper"):
    p = Paper(
        arxiv_id=arxiv_id,
        title=title,
        source=source,
        abstract="abstract text",
        summary={
            "tldr": f"tldr {arxiv_id}",
            "problem": "p",
            "method": "m",
            "key_points": ["k"],
            "results": "r",
            "limitations": "l",
            "why_it_matters": "w",
            "keywords": ["x"],
        },
    )
    session.add(p)
    session.commit()
    return p


def test_list_filter_and_search(client, session):
    _add(session, "1", "latest", "Attention Is All You Need")
    _add(session, "2", "classic", "Deep Residual Learning")

    body = client.get("/api/papers").json()
    assert body["total"] == 2
    assert body["items"][0]["tldr"].startswith("tldr")

    assert client.get("/api/papers", params={"source": "classic"}).json()["total"] == 1
    found = client.get("/api/papers", params={"q": "attention"}).json()
    assert [i["arxiv_id"] for i in found["items"]] == ["1"]


def test_detail_and_404(client, session):
    p = _add(session, "1", "latest")
    body = client.get(f"/api/papers/{p.id}").json()
    assert body["summary"]["key_points"] == ["k"]
    assert body["created_at"].endswith("Z") or "+00:00" in body["created_at"]
    assert client.get("/api/papers/999").status_code == 404


def test_classics_progress(client, session):
    seed_classics(session)
    body = client.get("/api/classics").json()
    assert body["total"] == 365
    assert body["done"] == 0
    assert body["items"][0]["position"] == 1


def test_sort_by_citations_puts_unknown_last(client, session):
    for arxiv_id, count in [("a", None), ("b", 50), ("c", 900)]:
        p = _add(session, arxiv_id, "classic")
        p.citation_count = count
    session.commit()

    items = client.get("/api/papers", params={"sort": "citations"}).json()["items"]

    assert [i["arxiv_id"] for i in items] == ["c", "b", "a"]
    assert items[0]["citation_count"] == 900
    assert client.get("/api/papers", params={"sort": "nope"}).status_code == 422
