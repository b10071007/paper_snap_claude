"""Condense a paper's abstract and stored summary into the sections of a Facebook post."""

import logging
from collections.abc import Mapping
from typing import Any, Protocol

import anthropic
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.services.facebook import markdown_to_text
from app.services.summarizer import FALLBACK_BETA

logger = logging.getLogger(__name__)

# Fields of the stored summary the digest is written from, with the labels the prompt uses.
SOURCE_FIELDS = {
    "tldr": "一句話摘要",
    "problem": "要解決的問題",
    "method": "方法",
    "results": "實驗結果",
    "why_it_matters": "重要性",
}


class DigestError(Exception):
    pass


class PostDigest(BaseModel):
    """The sections of a post. Also the LLM's structured-output schema."""

    abstract: str = Field(
        description="論文摘要：把原文摘要改寫得更精簡，3 到 4 句、約 150 到 250 字"
    )
    problem: str = Field(description="問題：論文要解決的問題，3 到 4 句、約 100 到 180 字")
    method: str = Field(description="方法：3 到 4 句、約 150 到 250 字")
    conclusion: str = Field(description="結論：主要成果與意義，3 到 4 句、約 100 到 180 字")


class Digester(Protocol):
    model_name: str

    def digest(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> PostDigest: ...


def build_prompt(title: str, summary: Mapping[str, Any], language: str, abstract: str = "") -> str:
    notes = "\n\n".join(
        f"## {label}\n{markdown_to_text(summary[key])}"
        for key, label in SOURCE_FIELDS.items()
        if summary.get(key)
    )
    if abstract.strip():
        notes = f"## 原文摘要\n{' '.join(abstract.split())}\n\n{notes}"
    return (
        "以下是一篇 AI 論文的原文摘要與閱讀筆記。請把它濃縮成 Facebook 粉絲專頁貼文的四個部分："
        "論文摘要（把原文摘要改寫得更精簡，3 到 4 句）、問題、方法、結論。"
        "讀者是對 AI 有興趣、但不一定是研究者的一般大眾，"
        "要讓他們在手機上幾秒內看懂這篇論文在做什麼、為什麼值得注意。\n"
        f"用{language}撰寫，專有名詞與模型名稱可保留英文。"
        "問題、方法、結論每段 3 到 4 句，寫具體的內容"
        "（方法的關鍵想法、最重要的一兩個數字），不要空泛的形容詞。"
        "只根據原文摘要與筆記內容，不要補充筆記沒有的資訊。"
        "貼文以純文字顯示：不要用 Markdown、條列符號、表格或 LaTeX，"
        "數學符號改用文字或 Unicode。\n\n"
        f"論文標題：{title}\n\n{notes}"
    )


class ClaudeDigester:
    def __init__(self, settings: Settings) -> None:
        key = settings.anthropic_api_key
        self._client = (
            anthropic.Anthropic(api_key=key.get_secret_value()) if key else anthropic.Anthropic()
        )
        self._settings = settings
        self.model_name = settings.facebook_digest_model

    def digest(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> PostDigest:
        s = self._settings
        params: dict[str, Any] = {
            "model": s.facebook_digest_model,
            "max_tokens": 8000,
            "messages": [
                {
                    "role": "user",
                    "content": build_prompt(title, summary, s.summary_language, abstract),
                }
            ],
            "output_config": {"effort": s.facebook_digest_effort},
            "output_format": PostDigest,
        }
        try:
            if s.anthropic_enable_fallback:
                response = self._client.beta.messages.parse(
                    **params, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self._client.messages.parse(**params)
        except anthropic.AuthenticationError as e:
            raise DigestError(
                "Claude 認證失敗：請執行 `ant auth login` 或設定 ANTHROPIC_API_KEY"
            ) from e
        except anthropic.RateLimitError as e:
            raise DigestError("Claude API 請求太頻繁") from e
        except anthropic.APIStatusError as e:
            raise DigestError(f"Claude API 錯誤（HTTP {e.status_code}）：{e.message}") from e
        except anthropic.APIConnectionError as e:
            raise DigestError("無法連線到 Claude API") from e

        if response.stop_reason == "refusal":
            raise DigestError("模型拒絕濃縮這篇論文")
        if response.stop_reason == "max_tokens":
            raise DigestError("濃縮結果超過 max_tokens 上限而被截斷")
        if response.parsed_output is None:
            raise DigestError("模型沒有回傳可解析的貼文段落")
        return response.parsed_output


class MockDigester:
    """No API calls: cuts the stored fields short. For dev (SUMMARIZER=mock) and tests."""

    model_name = "mock"

    @staticmethod
    def _cut(text: str | None, limit: int = 120) -> str:
        plain = markdown_to_text(text or "").replace("\n", " ")
        return plain if len(plain) <= limit else plain[:limit].rstrip() + "…"

    def digest(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> PostDigest:
        return PostDigest(
            abstract=self._cut(summary.get("tldr") or abstract),
            problem=self._cut(summary.get("problem")),
            method=self._cut(summary.get("method")),
            conclusion=self._cut(summary.get("results") or summary.get("why_it_matters")),
        )


def get_digester(settings: Settings) -> Digester:
    return MockDigester() if settings.summarizer == "mock" else ClaudeDigester(settings)
