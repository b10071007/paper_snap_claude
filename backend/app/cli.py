"""Run a job once from the command line, e.g. from an OS scheduler instead of the in-process one.

uv run python -m app.cli latest [--force]
uv run python -m app.cli classic [--force]
uv run python -m app.cli citations          # refresh citation counts (Semantic Scholar)
uv run python -m app.cli resummarize 3 5   # summarize stored papers again, e.g. after a
uv run python -m app.cli resummarize --all  # prompt change (calls the summarizer each time)
uv run python -m app.cli facebook --dry-run      # print the next Facebook post, post nothing
uv run python -m app.cli facebook [--paper 12]   # post the next (or the given) paper
uv run python -m app.cli facebook --source classic  # next classic in list order (or: latest)
uv run python -m app.cli facebook --paper 12 --repost  # post a paper again (delete the old post
                                                       # on Facebook yourself)
uv run python -m app.cli facebook --dry-run --paper 12 --redigest  # condense the post again
uv run python -m app.cli video-script 12          # short-video storyboard of a paper
uv run python -m app.cli video-script 12 --json   # as JSON, for the render pipeline
uv run python -m app.cli video-script 12 --regenerate  # write it again (one Claude call)
uv run python -m app.cli video-assets 12  # narration audio (edge-tts) + video.json for video/
The post's three sections are condensed by Claude once per paper (also on --dry-run) and kept.
"""

import argparse
import logging
import sys
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.db import get_sessionmaker, init_db
from app.jobs import (
    JobError,
    build_facebook_post,
    next_facebook_paper,
    paper_link,
    paper_video_script,
    refresh_citations,
    resummarize_paper,
    run_classic_job,
    run_facebook_job,
    run_latest_job,
    seed_classics,
)
from app.models import Paper
from app.services.summarizer import SummarizerError
from app.services.video_assets import (
    TAIWAN_VOICES,
    AssetError,
    azure_synthesizer,
    build_assets,
    edge_synthesizer,
)
from app.services.video_script import format_script, to_json, validate_script

# The Remotion project's public folder (repo root / video / public).
VIDEO_PUBLIC = Path(__file__).resolve().parents[2] / "video" / "public"
# Narration already synthesized, by voice, rate and text (see edge_synthesizer).
TTS_CACHE = VIDEO_PUBLIC.parent / ".tts-cache"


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
    p = sub.add_parser("facebook", help="post one paper to the Facebook Page")
    p.add_argument("--paper", type=int, help="paper id (default: newest not posted yet)")
    p.add_argument(
        "--source",
        choices=["classic", "latest"],
        help="without --paper: the next classic (list order) or the newest daily paper",
    )
    p.add_argument("--dry-run", action="store_true", help="print the post, publish nothing")
    p.add_argument(
        "--repost", action="store_true", help="with --paper: post again even if already posted"
    )
    p.add_argument(
        "--redigest", action="store_true", help="condense the post again (one Claude call)"
    )
    p = sub.add_parser("video-script", help="write a paper's short-video storyboard")
    p.add_argument("paper", type=int, help="paper id")
    p.add_argument("--json", action="store_true", help="print JSON instead of a storyboard")
    p.add_argument("--regenerate", action="store_true", help="write it again (one Claude call)")
    p = sub.add_parser("video-assets", help="narration audio and video.json for the renderer")
    p.add_argument("paper", type=int, help="paper id (writes its video script first if needed)")
    p.add_argument("--out", type=Path, default=VIDEO_PUBLIC, help=f"default: {VIDEO_PUBLIC}")
    p.add_argument("--voice", choices=list(TAIWAN_VOICES), help="default: VIDEO_VOICE")
    p.add_argument("--rate", type=int, help="percent faster (+) or slower (-); default: VIDEO_RATE")
    p.add_argument("--tts", choices=["edge", "azure"], help="speech engine; default: VIDEO_TTS")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    with get_sessionmaker()() as session:
        if args.command == "resummarize":
            return _resummarize(session, args, parser)
        if args.command == "video-script":
            return _video_script(session, args)
        if args.command == "video-assets":
            return _video_assets(session, args)
        if args.command == "facebook" and args.repost and args.paper is None:
            parser.error("facebook: --repost needs --paper")
        if args.command == "facebook" and args.dry_run:
            return _facebook_dry_run(session, args.paper, args.redigest, args.source)
        if args.command == "citations":
            run = refresh_citations(session)
        elif args.command == "facebook":
            if args.redigest and args.paper is not None:
                _clear_digest(session, args.paper)
            run = run_facebook_job(
                session, paper_id=args.paper, repost=args.repost, source=args.source
            )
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


def _video_assets(session, args) -> int:
    paper = session.get(Paper, args.paper)
    if paper is None:
        print(f"找不到論文 id={args.paper}")
        return 1
    settings = get_settings()
    try:
        script = paper_video_script(session, paper, settings)
        voice = args.voice or settings.video_voice
        rate = settings.video_rate if args.rate is None else args.rate
        if (args.tts or settings.video_tts) == "azure":
            key = settings.azure_speech_key
            synthesize = azure_synthesizer(
                key.get_secret_value() if key else "",
                settings.azure_speech_region or "",
                voice,
                rate,
                cache_dir=TTS_CACHE,
            )
        else:
            synthesize = edge_synthesizer(voice, rate, cache_dir=TTS_CACHE)
        manifest = build_assets(
            paper,
            script,
            args.out,
            synthesize,
            link=paper_link(paper, settings),
            voice=TAIWAN_VOICES[voice],
        )
    except (JobError, AssetError) as e:
        print(e)
        return 1
    print(f"#{paper.id}：{len(manifest['segments'])} 段、約 {manifest['total_seconds']} 秒")
    for seg in manifest["segments"]:
        print(
            f"  {seg['audio']} {seg['visual']:<12} 旁白 {seg['audio_seconds']}s"
            f" → 本段 {seg['seconds']}s（腳本預估 {seg['planned_seconds']}s）"
        )
    print(f"已寫入 {args.out / 'video.json'}")
    return 0


def _video_script(session, args) -> int:
    paper = session.get(Paper, args.paper)
    if paper is None:
        print(f"找不到論文 id={args.paper}")
        return 1
    try:
        script = paper_video_script(session, paper, get_settings(), regenerate=args.regenerate)
    except JobError as e:
        print(e)
        return 1
    if args.json:
        print(to_json(script))
    else:
        print(f"--- #{paper.id} {paper.arxiv_id} {paper.title} ---\n")
        print(format_script(script))
    for problem in validate_script(script):
        print(f"注意：{problem}", file=sys.stderr)
    return 0


def _clear_digest(session, paper_id: int) -> None:
    paper = session.get(Paper, paper_id)
    if paper is not None:
        paper.fb_digest = None
        session.commit()


def _facebook_dry_run(
    session, paper_id: int | None, redigest: bool = False, source: str | None = None
) -> int:
    settings = get_settings()
    paper = session.get(Paper, paper_id) if paper_id else next_facebook_paper(session, source)
    if paper is None or not paper.summary:
        print("沒有可發佈的論文" if paper_id is None else f"找不到已摘要的論文 id={paper_id}")
        return 1
    if redigest:
        _clear_digest(session, paper.id)
    try:
        text = build_facebook_post(session, paper, settings)
    except JobError as e:
        print(e)
        return 1
    print(f"--- #{paper.id} {paper.arxiv_id}（dry run，不會發佈）---\n")
    print(text)
    if not settings.facebook_enabled:
        print("\n（注意：尚未設定 FACEBOOK_WEBHOOK_URL 或 FACEBOOK_PAGE_ID / FACEBOOK_PAGE_TOKEN）")
    elif settings.facebook_webhook_url:
        print("\n（發文方式：webhook）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
