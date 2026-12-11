"""Turn a paper (PDF or abstract) into a structured PaperSummary."""

import base64
import logging
from typing import Any, Protocol

import anthropic

from app.core.config import Settings, get_settings
from app.schemas import PaperSummary
from app.services.arxiv_client import ArxivPaper

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class SummarizerError(Exception):
    pass


class Summarizer(Protocol):
    model_name: str

    def summarize(self, paper: ArxivPaper, pdf: bytes | None) -> PaperSummary: ...


def build_prompt(paper: ArxivPaper, language: str, has_pdf: bool) -> str:
    source = "附上的 PDF 全文" if has_pdf else "下方的摘要（無法取得全文）"
    return (
        f"請閱讀這篇 arXiv 論文（{source}），為想快速掌握重點的 AI 工程師與研究者整理筆記。\n"
        f"所有欄位請用{language}撰寫；專有名詞、模型名稱與數學符號可保留英文。\n"
        "內容要具體：寫出方法的關鍵設計、實驗用的資料集與主要數字，不要空泛的形容詞。"
        "只根據論文內容回答，論文沒提到的不要臆測。"
        "欄位內容會以 Markdown 顯示，可使用條列、粗體與表格。"
        "數學式與帶上下標的符號一律用 LaTeX：行內用 $...$（例如 $\\lambda_{KL}$、$2^N$、"
        "$\\hat{z}_t = \\hat{\\mu}_t + \\tau \\odot \\hat{\\sigma}_t \\odot \\epsilon$），"
        "獨立一行的公式用 $$...$$；不要用 _ 或 ^ 直接寫在一般文字裡，"
        "也不要把公式放進反引號 `...`（反引號只用於程式碼、函式或工具名稱，例如 `image_search`）。"
        "一般數字與百分比不需要放進 $，也不要用 $ 表示金額。\n\n"
        f"標題：{paper.title}\n"
        f"作者：{', '.join(paper.authors[:20])}\n"
        f"arXiv：{paper.arxiv_id}\n"
        f"摘要：{paper.abstract}"
    )


class ClaudeSummarizer:
    """Claude reads the PDF directly (document block) and returns structured JSON."""

    def __init__(self, settings: Settings) -> None:
        # Credentials: ANTHROPIC_API_KEY (env or backend/.env), else an `ant auth login` profile.
        key = settings.anthropic_api_key
        self._client = (
            anthropic.Anthropic(api_key=key.get_secret_value()) if key else anthropic.Anthropic()
        )
        self._settings = settings
        self.model_name = settings.anthropic_model

    def summarize(self, paper: ArxivPaper, pdf: bytes | None) -> PaperSummary:
        s = self._settings
        content: list[dict[str, Any]] = []
        if pdf:
            content.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": base64.b64encode(pdf).decode("ascii"),
                    },
                    "title": paper.title,
                }
            )
        content.append({"type": "text", "text": build_prompt(paper, s.summary_language, bool(pdf))})

        params: dict[str, Any] = {
            "model": s.anthropic_model,
            "max_tokens": s.anthropic_max_tokens,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": s.anthropic_effort},
            "output_format": PaperSummary,
        }
        try:
            if s.anthropic_enable_fallback:
                # On a safety refusal the API re-runs the request on a fallback model.
                response = self._client.beta.messages.parse(
                    **params, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self._client.messages.parse(**params)
        except anthropic.AuthenticationError as e:
            raise SummarizerError(
                "Claude 認證失敗：請執行 `ant auth login` 或設定 ANTHROPIC_API_KEY"
            ) from e
        except anthropic.RateLimitError as e:
            raise SummarizerError("Claude API 請求太頻繁") from e
        except anthropic.APIStatusError as e:
            raise SummarizerError(f"Claude API 錯誤（HTTP {e.status_code}）：{e.message}") from e
        except anthropic.APIConnectionError as e:
            raise SummarizerError("無法連線到 Claude API") from e

        if response.stop_reason == "refusal":
            raise SummarizerError("模型拒絕摘要這篇論文")
        if response.stop_reason == "max_tokens":
            raise SummarizerError("摘要超過 max_tokens 上限而被截斷")
        if response.parsed_output is None:
            raise SummarizerError("模型沒有回傳可解析的摘要")
        return response.parsed_output


class MockSummarizer:
    """No API calls: builds a placeholder summary from the abstract. For dev and tests."""

    model_name = "mock"

    def summarize(self, paper: ArxivPaper, pdf: bytes | None) -> PaperSummary:
        first = paper.abstract.split(". ")[0] if paper.abstract else paper.title
        return PaperSummary(
            tldr=f"[mock] {first}",
            problem="[mock] 尚未呼叫 LLM；設定 SUMMARIZER=anthropic 以產生真正的摘要。",
            method="[mock]",
            key_points=[f"[mock] 已讀取 PDF：{'是' if pdf else '否'}"],
            results="[mock]",
            limitations="[mock]",
            why_it_matters="[mock]",
            keywords=paper.categories[:5],
        )


def get_summarizer(settings: Settings | None = None) -> Summarizer:
    settings = settings or get_settings()
    match settings.summarizer:
        case "anthropic":
            return ClaudeSummarizer(settings)
        case "mock":
            return MockSummarizer()
        case other:
            raise ValueError(f"Unknown SUMMARIZER: {other!r} (use 'anthropic' or 'mock')")
