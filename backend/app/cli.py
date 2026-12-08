"""Run a job once from the command line, e.g. from an OS scheduler instead of the in-process one.

uv run python -m app.cli latest [--force]
uv run python -m app.cli classic [--force]
"""

import argparse
import logging
import sys

from app.db import get_sessionmaker, init_db
from app.jobs import run_classic_job, run_latest_job, seed_classics


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    parser.add_argument("job", choices=["latest", "classic"])
    parser.add_argument("--force", action="store_true", help="run even if it already ran today")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    with get_sessionmaker()() as session:
        seed_classics(session)
        runner = run_latest_job if args.job == "latest" else run_classic_job
        run = runner(session, force=args.force)
    print(f"{run.job}: {run.status} — {run.message}")
    return 1 if run.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
