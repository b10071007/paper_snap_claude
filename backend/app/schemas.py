from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _assume_utc(v: datetime) -> datetime:
    # SQLite drops tzinfo; every stored time is UTC.
    return v.replace(tzinfo=UTC) if v and v.tzinfo is None else v


UTCDateTime = Annotated[datetime, AfterValidator(_assume_utc)]


class PaperSummary(BaseModel):
    """What the summarizer extracts from a paper. Also the LLM's structured-output schema."""

    tldr: str = Field(description="一到兩句話的核心摘要")
    problem: str = Field(description="論文要解決的問題與動機")
    method: str = Field(description="提出的方法或核心想法")
    key_points: list[str] = Field(description="3-6 個重點")
    results: str = Field(description="主要實驗結果或發現")
    limitations: str = Field(description="限制或未解問題")
    why_it_matters: str = Field(description="為什麼值得讀、對領域的影響")
    keywords: list[str] = Field(description="3-8 個關鍵字")


class PaperListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    arxiv_id: str
    title: str
    authors: list[str]
    categories: list[str]
    published_at: UTCDateTime | None
    source: str
    tldr: str | None = None
    created_at: UTCDateTime
    citation_count: int | None = None
    influential_citation_count: int | None = None
    citations_updated_at: UTCDateTime | None = None


class PaperDetail(PaperListItem):
    abstract: str
    abs_url: str
    pdf_url: str
    summary: PaperSummary | None
    content_source: str
    summarizer_model: str


class PaperPage(BaseModel):
    items: list[PaperListItem]
    total: int
    page: int
    page_size: int


class ClassicItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    title: str
    year: int
    topic: str
    arxiv_id: str | None
    status: str
    paper_id: int | None


class ClassicProgress(BaseModel):
    total: int
    done: int
    items: list[ClassicItem]


class JobRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job: str
    status: str
    message: str
    paper_id: int | None
    started_at: UTCDateTime
    finished_at: UTCDateTime | None
