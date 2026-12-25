from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    """App settings, read from environment variables and backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Paper Snap API"
    cors_origins: list[str] = ["http://localhost:5173"]
    # SQLAlchemy URL. SQLite by default (relative to backend/); Postgres etc. also work.
    database_url: str = "sqlite:///data/paper_snap.db"

    # Summarizer: "anthropic" (Claude) or "mock" (no API key, for dev/tests).
    summarizer: str = "mock"
    summary_language: str = "繁體中文"

    # Read from backend/.env too (pydantic-settings does not export .env to os.environ,
    # so the SDK would not see it otherwise). Unset: the SDK falls back to its own lookup.
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: Effort = "medium"
    anthropic_max_tokens: int = 16000
    anthropic_enable_fallback: bool = True

    # arXiv
    arxiv_categories: list[str] = ["cs.AI", "cs.LG", "cs.CL", "cs.CV"]
    # PDFs larger than this are summarized from the abstract only (API limit is 32 MB/request).
    max_pdf_bytes: int = 25 * 1024 * 1024

    # Scheduler (cron, in scheduler_timezone). Disable when running several API workers.
    scheduler_enabled: bool = True
    scheduler_timezone: str = "Asia/Taipei"
    latest_job_cron: str = "0 9 * * *"
    classic_job_cron: str = "30 9 * * *"
    citations_job_cron: str = "0 10 * * *"

    # Semantic Scholar works without a key (shared, rate-limited pool); a key raises the limit.
    semantic_scholar_api_key: SecretStr | None = None

    # Facebook Page auto-posting, one of two ways (off until one is configured):
    # - a webhook (e.g. a Make scenario that posts to the Page with its own reviewed Meta app);
    #   it receives JSON {"message", "link"} and should answer {"id": "<post id>"}.
    #   Takes precedence over the Graph API settings below. Secret: anyone with it can post.
    facebook_webhook_url: SecretStr | None = None
    # - the Graph API with your own Meta app: Page id and a Page access token.
    facebook_page_id: str | None = None
    facebook_page_token: SecretStr | None = None
    facebook_graph_version: str = "v23.0"
    # Two posting slots, one paper each: the next classic in reading-list order (so the series
    # never skips a number), and the newest daily paper not posted yet.
    facebook_classic_cron: str = "0 12 * * *"
    facebook_latest_cron: str = "0 20 * * *"
    # Each post's three sections (problem / method / conclusion) are condensed from the stored
    # summary by Claude once per paper and kept in papers.fb_digest. SUMMARIZER=mock skips Claude.
    facebook_digest_model: str = "claude-opus-5-5"
    facebook_digest_effort: Effort = "low"
    # Short-video storyboards (`python -m app.cli video-script`), written by Claude once per
    # paper and kept in papers.video_script. SUMMARIZER=mock skips Claude.
    video_script_model: str = "claude-opus-5-5"
    video_script_effort: Effort = "medium"
    # Narration (`python -m app.cli video-assets`): a Taiwan voice, yunjhe (male), hsiaochen or
    # hsiaoyu (female); rate in percent faster (+) / slower (-). Engine: edge-tts (free, no key,
    # unofficial and rate-limited) or azure (Azure Speech: needs the resource's key and region).
    video_voice: Literal["yunjhe", "hsiaochen", "hsiaoyu"] = "yunjhe"
    video_rate: int = 15
    video_tts: Literal["edge", "azure"] = "edge"
    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    # Public site URL, e.g. https://papers.example.com: posts link to its paper page.
    # Unset: posts link to the paper on arXiv.
    site_url: str | None = None

    @property
    def facebook_enabled(self) -> bool:
        return bool(
            self.facebook_webhook_url or (self.facebook_page_id and self.facebook_page_token)
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
