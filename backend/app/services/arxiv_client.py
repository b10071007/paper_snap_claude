"""Thin wrapper over the `arxiv` package: find papers and download their PDFs."""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher

import arxiv
import httpx

logger = logging.getLogger(__name__)

# arXiv asks API clients to wait ~3 s between requests.
_client = arxiv.Client(page_size=50, delay_seconds=3.0, num_retries=3)


@dataclass
class ArxivPaper:
    arxiv_id: str  # versionless short id, e.g. "1706.03762"
    title: str
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    categories: list[str] = field(default_factory=list)
    published_at: datetime | None = None
    abs_url: str = ""
    pdf_url: str = ""


def _strip_version(short_id: str) -> str:
    return re.sub(r"v\d+$", "", short_id)


def _to_paper(r: arxiv.Result) -> ArxivPaper:
    short_id = _strip_version(r.get_short_id())
    return ArxivPaper(
        arxiv_id=short_id,
        title=" ".join(r.title.split()),
        authors=[a.name for a in r.authors],
        abstract=" ".join(r.summary.split()),
        categories=list(r.categories),
        published_at=r.published,
        abs_url=f"https://arxiv.org/abs/{short_id}",
        pdf_url=r.pdf_url or f"https://arxiv.org/pdf/{short_id}",
    )


def iter_latest(categories: Iterable[str], limit: int = 50) -> Iterable[ArxivPaper]:
    """Newest submissions in the given categories, newest first."""
    query = " OR ".join(f"cat:{c}" for c in categories)
    search = arxiv.Search(
        query=query,
        max_results=limit,
        sort_by=arxiv.SortCriterion.SubmittedDate,
        sort_order=arxiv.SortOrder.Descending,
    )
    for r in _client.results(search):
        yield _to_paper(r)


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()


def find_by_title(title: str, min_similarity: float = 0.9) -> ArxivPaper | None:
    """Best title match on arXiv, or None. Among equally good matches the earliest wins."""
    words = normalize_title(title).split()
    # Phrase search on the title field first, then a looser all-words search.
    queries = [f'ti:"{" ".join(words)}"', " AND ".join(f"ti:{w}" for w in words[:12])]
    for query in queries:
        search = arxiv.Search(query=query, max_results=10)
        candidates = [_to_paper(r) for r in _client.results(search)]
        scored = [(title_similarity(title, p.title), p) for p in candidates]
        good = [(s, p) for s, p in scored if s >= min_similarity]
        if good:
            best_score = max(s for s, _ in good)
            best = [p for s, p in good if s >= best_score - 0.02]
            return min(best, key=lambda p: p.published_at or datetime.max)
    return None


def get_by_id(arxiv_id: str) -> ArxivPaper | None:
    results = list(_client.results(arxiv.Search(id_list=[arxiv_id])))
    return _to_paper(results[0]) if results else None


def download_pdf(url: str, max_bytes: int) -> bytes | None:
    """PDF bytes, or None if the download fails or the file exceeds max_bytes."""
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as resp:
            resp.raise_for_status()
            chunks: list[bytes] = []
            size = 0
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    logger.warning("PDF %s exceeds %d bytes; using abstract only", url, max_bytes)
                    return None
                chunks.append(chunk)
    except httpx.HTTPError:
        logger.exception("PDF download failed: %s", url)
        return None
    data = b"".join(chunks)
    return data if data.startswith(b"%PDF") else None
