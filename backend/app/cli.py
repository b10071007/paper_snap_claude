"""Run a job once from the command line, e.g. from an OS scheduler instead of the in-process one.

uv run python -m app.cli latest [--force]
uv run python -m app.cli classic [--force]
uv run python -m app.cli citations          # refresh citation counts (Semantic Scholar)
uv run python -m app.cli resummarize 3 5   # summarize stored papers again, e.g. after a
uv run python -m app.cli resummarize --all  # prompt change (calls the summarizer each time)
"""

import argparse
import logging
import sys

from sqlalchemy import select

from app.db import get_sessionmaker, init_db
from app.jobs import (
    JobError,
    refresh_citations,
    resummarize_paper,
    run_classic_job,
    run_latest_job,
    seed_classics,
)
from app.models import Paper
from app.services.summarizer import SummarizerError


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for job in ("latest", "classic"):
        p = sub.add_parser(job, help=f"run the {job} job once")
        p.add_argument("--force", action="store_true", help="run even if it already ran today")
    sub.add_parser("citations", help="refresh citation counts of every stored paper")
    p = sub.add_parser("resummarize", help="summarize stored papers again (calls the summarizer)")
    p.add_argument("ids", nargs="*", type=int, help="paper ids")
    p.add_argument("--all", action="store_true", help="every stored paper")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    with get_sessionmaker()() as session:
        if args.command == "resummarize":
            return _resummarize(session, args, parser)
        if args.command == "citations":
            run = refresh_citations(session)
        else:
            seed_classics(session)
            runner = run_latest_job if args.command == "latest" else run_classic_job
            run = runner(session, force=args.force)
    print(f"{run.job}: {run.status} — {run.message}")
    return 1 if run.status == "failed" else 0


def _resummarize(session, args, parser) -> int:
    if args.all == bool(args.ids):
        parser.error("resummarize: give paper ids or --all (not both)")
    ids = args.ids or list(session.scalars(select(Paper.id).order_by(Paper.id)))
    failed = 0
    for paper_id in ids:
        try:
            row = resummarize_paper(session, paper_id)
            print(f"#{paper_id} ok — {row.arxiv_id} {row.title[:60]}（{row.content_source}）")
        except (SummarizerError, JobError) as e:
            session.rollback()
            failed += 1
            print(f"#{paper_id} failed — {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
