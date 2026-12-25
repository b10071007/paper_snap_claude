from datetime import UTC, datetime

import azure.cognitiveservices.speech as speechsdk
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.db import init_db
from app.services import arxiv_client, citations, facebook, video_assets
from app.services.arxiv_client import ArxivPaper
from app.services.summarizer import MockSummarizer


def make_paper(arxiv_id: str, title: str = "A Paper") -> ArxivPaper:
    return ArxivPaper(
        arxiv_id=arxiv_id,
        title=title,
        authors=["Ada Lovelace"],
        abstract="We do a thing. It works.",
        categories=["cs.LG"],
        published_at=datetime(2024, 1, 1, tzinfo=UTC),
        abs_url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, summarizer="mock", scheduler_enabled=False)


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_db(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
def summarizer() -> MockSummarizer:
    return MockSummarizer()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never touch arXiv, Semantic Scholar or Facebook: stub every network call."""
    monkeypatch.setattr(arxiv_client, "iter_latest", lambda cats, limit=50: iter([]))
    monkeypatch.setattr(arxiv_client, "find_by_title", lambda title: None)
    monkeypatch.setattr(arxiv_client, "get_by_id", lambda arxiv_id: None)
    monkeypatch.setattr(arxiv_client, "download_pdf", lambda url, max_bytes: b"%PDF-1.4 fake")
    monkeypatch.setattr(citations, "fetch_citations", lambda ids, api_key=None: {})

    def no_edge_tts(*args, **kwargs):
        raise AssertionError("tests must not call edge-tts: pass a fake synthesizer")

    monkeypatch.setattr(video_assets.edge_tts, "Communicate", no_edge_tts)

    def no_azure_speech(*args, **kwargs):
        raise AssertionError("tests must not call Azure Speech: pass a fake synthesizer")

    monkeypatch.setattr(speechsdk, "SpeechSynthesizer", no_azure_speech)

    def no_facebook(*args, **kwargs):
        raise AssertionError("tests must stub facebook.publish explicitly")

    monkeypatch.setattr(facebook, "publish", no_facebook)
    monkeypatch.setattr(facebook, "publish_via_webhook", no_facebook)
