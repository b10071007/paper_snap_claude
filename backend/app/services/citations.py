"""Citation counts from the Semantic Scholar Graph API (free; a key only raises rate limits)."""

import logging
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

BATCH_URL = "https://api.semanticscholar.org/graph/v1/paper/batch"
FIELDS = "citationCount,influentialCitationCount"
MAX_BATCH = 500  # API limit per request
RETRIES = 4


class CitationError(Exception):
    pass


@dataclass
class Citations:
    count: int
    influential: int


def fetch_citations(arxiv_ids: list[str], api_key: str | None = None) -> dict[str, Citations]:
    """Citation counts keyed by arXiv id. Papers Semantic Scholar doesn't know are left out.

    Raises CitationError when the API keeps failing (rate limits, network errors).
    """
    headers = {"x-api-key": api_key} if api_key else {}
    found: dict[str, Citations] = {}
    for start in range(0, len(arxiv_ids), MAX_BATCH):
        chunk = arxiv_ids[start : start + MAX_BATCH]
        rows = _post_batch([f"arXiv:{i}" for i in chunk], headers)
        # The response lists one entry per requested id, in order; null when unknown.
        for arxiv_id, row in zip(chunk, rows, strict=True):
            if row and row.get("citationCount") is not None:
                found[arxiv_id] = Citations(
                    count=row["citationCount"],
                    influential=row.get("influentialCitationCount") or 0,
                )
    return found


def _post_batch(ids: list[str], headers: dict[str, str]) -> list[dict | None]:
    last_error = ""
    for attempt in range(RETRIES):
        try:
            resp = httpx.post(
                BATCH_URL, params={"fields": FIELDS}, json={"ids": ids}, headers=headers, timeout=30
            )
        except httpx.HTTPError as e:
            last_error = f"{type(e).__name__}: {e}"
        else:
            if resp.status_code == 200:
                return resp.json()
            last_error = f"HTTP {resp.status_code}"
            # Unauthenticated requests share a rate-limited pool: back off on 429 / 5xx.
            if resp.status_code != 429 and resp.status_code < 500:
                break
        if attempt < RETRIES - 1:
            time.sleep(2**attempt * 2)
    raise CitationError(f"Semantic Scholar 查詢失敗（{last_error}）")
