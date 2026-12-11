from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ClassicPaper, Paper
from app.schemas import ClassicItem, ClassicProgress, PaperDetail, PaperListItem, PaperPage

router = APIRouter(tags=["papers"])
SessionDep = Annotated[Session, Depends(get_session)]


def _list_item(p: Paper) -> PaperListItem:
    item = PaperListItem.model_validate(p)
    item.tldr = (p.summary or {}).get("tldr")
    return item


@router.get("/papers", response_model=PaperPage)
def list_papers(
    session: SessionDep,
    source: Literal["latest", "classic"] | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["added", "citations"] = "added",
) -> PaperPage:
    stmt = select(Paper)
    if source:
        stmt = stmt.where(Paper.source == source)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Paper.title.ilike(like), Paper.abstract.ilike(like)))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = [Paper.created_at.desc(), Paper.id.desc()]
    if sort == "citations":
        order.insert(0, Paper.citation_count.desc().nulls_last())
    rows = session.scalars(
        stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return PaperPage(
        items=[_list_item(p) for p in rows], total=total, page=page, page_size=page_size
    )


@router.get("/papers/{paper_id}", response_model=PaperDetail)
def get_paper(paper_id: int, session: SessionDep) -> PaperDetail:
    paper = session.get(Paper, paper_id)
    if paper is None:
        raise HTTPException(404, "Paper not found")
    detail = PaperDetail.model_validate(paper)
    detail.tldr = (paper.summary or {}).get("tldr")
    return detail


@router.get("/classics", response_model=ClassicProgress)
def list_classics(session: SessionDep) -> ClassicProgress:
    rows = session.scalars(select(ClassicPaper).order_by(ClassicPaper.position)).all()
    return ClassicProgress(
        total=len(rows),
        done=sum(r.status == "done" for r in rows),
        items=[ClassicItem.model_validate(r) for r in rows],
    )
