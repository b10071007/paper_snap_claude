"""Write a short vertical video's storyboard (scenes with narration) from a paper's summary.

The script is the input of the video pipeline: narration goes to text-to-speech, each scene's
visual fields drive a render template (e.g. Remotion), so the schema is explicit about which
fields are spoken (plain text) and which are shown (short text, LaTeX for formulas).
"""

import json
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any, Literal, Protocol

import anthropic
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.services.facebook import markdown_to_text
from app.services.summarizer import FALLBACK_BETA

logger = logging.getLogger(__name__)

# Fields of the stored summary the script is written from, with the labels the prompt uses.
# Kept as Markdown/LaTeX: a formula scene may quote the summary's LaTeX.
SOURCE_FIELDS = {
    "tldr": "一句話摘要",
    "problem": "要解決的問題",
    "method": "方法",
    "key_points": "重點",
    "results": "實驗結果",
    "why_it_matters": "重要性",
}

MIN_SECONDS = 25
# Narration faster than this (characters per second) sounds rushed; Mandarin speech is ~4-5.
MAX_CHARS_PER_SECOND = 5.0
# A bullet on a phone screen gets cramped past this many characters.
MAX_BULLET_CHARS = 10
CTA_SECONDS = 3
MAX_SECONDS = 60
# Scenes between the hook and the call to action; more would not fit in MAX_SECONDS.
MIN_SCENES = 5
MAX_SCENES = 7

# Scenes drawn with a schematic: at least this many, so the video isn't only text.
MIN_ILLUSTRATIONS = 2
MAX_ILLUSTRATIONS = 3

# "figure" (the paper's own figure) stays readable in cached scripts but is not offered:
# there are no figure images yet.
Visual = Literal[
    "title", "key_number", "formula", "diagram", "bullets", "illustration", "figure", "text"
]

# Colors of the video template (video/src/PaperShort.tsx), for the illustrations.
ILLUSTRATION_PALETTE = "#38bdf8（藍）、#fbbf24（黃）、#f8fafc（白）、#94a3b8（灰）、#f87171（紅）"


class ScriptError(Exception):
    pass


class Scene(BaseModel):
    narration: str = Field(
        description=(
            "旁白：會交給語音合成朗讀的口語句子。純文字，不要 Markdown 或 LaTeX；"
            "數學與縮寫寫成唸得出來的樣子（例如「O n 平方」、「GPT 四」）。"
            "一到兩句，每句 15 字以內"
        )
    )
    duration_seconds: int = Field(
        description="這一幕的秒數，2 到 8 秒，約等於旁白唸完的時間（中文約每秒 4 到 5 字）"
    )
    visual: Visual = Field(
        description=(
            "畫面類型：title=論文標題卡；key_number=放大一個關鍵數字；formula=顯示公式；"
            "diagram=方法流程或架構的方塊圖；bullets=2 到 3 個短條列；"
            "illustration=示意圖（在 illustration_svg 畫出概念）；text=一句大字。"
            "不要用 figure"
        )
    )
    on_screen_text: str = Field(
        description=(
            "畫面上的大字：最多 20 字，強調旁白的重點，不要逐字重複旁白。"
            f"bullets 用換行分隔每一條、每條 {MAX_BULLET_CHARS} 字以內；"
            "key_number 寫數字與單位，例如「BLEU +2.0」"
        )
    )
    formula: str = Field(
        default="",
        description=(
            "visual 為 formula 時的 LaTeX（不含 $ 符號），只寫一條短公式、只放數學符號，"
            "不要用 \\text 放中文（文字寫在 on_screen_text）；其他類型留空"
        ),
    )
    diagram_steps: list[str] = Field(
        default_factory=list,
        description="visual 為 diagram 時的流程步驟，3 到 5 個、每個 8 字以內；其他類型留空",
    )
    figure_hint: str = Field(default="", description="不使用，留空")
    illustration_svg: str = Field(
        default="",
        description=(
            "visual 為 illustration 時的示意圖，一段完整的 SVG 原始碼；其他類型留空。"
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600">，背景透明'
            "（影片底色是深藍色）。圖要填滿畫布，主體至少占寬度的 80%，不要只畫在中間一小塊。"
            "扁平、簡潔的圖示風格：圓形、方塊、線條、箭頭，"
            f"線條粗 4 以上，只用這些顏色：{ILLUSTRATION_PALETTE}，可用半透明填色。"
            "把概念畫出來，例如神經網路的節點與連線、資料流向、前後對比、規模比較；"
            "不要畫成文字方塊或條列。文字最多 3 個短標籤、每個 6 字以內、字級 36 以上，"
            "不要重複 on_screen_text 的字（大字會顯示在圖的下方）。"
            '要依序出現的元素放在 <g data-step="1">、<g data-step="2">…（最多 4 步），'
            "順序配合旁白。不要用 <script>、<image>、<foreignObject>、外部連結、"
            "filter 或 CSS 動畫"
        ),
    )


class VideoScript(BaseModel):
    """A short video's storyboard. Also the LLM's structured-output schema."""

    hook: str = Field(
        description=(
            "開場鉤子：影片開頭的旁白，一句話拋出驚人的結果或讓人好奇的問題，"
            "不要以論文標題或「今天介紹」開頭。15 字以內"
        )
    )
    hook_seconds: int = Field(
        description="開場鉤子的秒數，2 到 4 秒，約等於旁白唸完的時間（中文約每秒 4 到 5 字）"
    )
    hook_text: str = Field(description="開場鉤子畫面上的大字，12 字以內")
    scenes: list[Scene] = Field(
        description=(
            f"鉤子之後的分鏡，{MIN_SCENES} 到 {MAX_SCENES} 幕，"
            "依序是：問題 → 方法的關鍵想法 → 最重要的結果 → 為什麼重要。每 2 到 8 秒換一幕，"
            f"連同鉤子與結尾總長不超過 {MAX_SECONDS} 秒"
        )
    )
    cta: str = Field(
        description="結尾旁白：一句話引導觀眾去看完整摘要（連結在留言或說明），15 字以內"
    )
    caption: str = Field(description="發佈影片時的說明文字：2 到 3 句純文字，不要 hashtag")
    hashtags: list[str] = Field(description="3 到 6 個 hashtag，不含 # 符號")

    @property
    def total_seconds(self) -> int:
        return self.hook_seconds + sum(s.duration_seconds for s in self.scenes) + CTA_SECONDS


class ScriptWriter(Protocol):
    model_name: str

    def write(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> VideoScript: ...


def _field_text(value: Any) -> str:
    if isinstance(value, list):
        return "\n".join(f"- {item}" for item in value)
    return str(value)


def build_prompt(title: str, summary: Mapping[str, Any], language: str, abstract: str = "") -> str:
    notes = "\n\n".join(
        f"## {label}\n{_field_text(summary[key])}"
        for key, label in SOURCE_FIELDS.items()
        if summary.get(key)
    )
    if abstract.strip():
        notes = f"## 原文摘要\n{' '.join(abstract.split())}\n\n{notes}"
    return (
        "以下是一篇 AI 論文的原文摘要與閱讀筆記。請把它寫成一支 30 到 60 秒的直式短影片"
        "（Facebook Reels、YouTube Shorts）的分鏡腳本。\n"
        "觀眾是在手機上滑影片、對 AI 有興趣但不一定是研究者的一般大眾，"
        "多數人靜音觀看，而且前 2 秒不夠吸引人就會滑走。\n\n"
        "寫作原則：\n"
        "- 一支影片只講一個核心觀念：這篇論文解決什麼問題、關鍵想法是什麼、效果多好。\n"
        "- 開場鉤子直接給最驚人的結果或最反直覺的問題，不要先唸標題。\n"
        "- 旁白是說給人聽的口語：句子短、每句 15 字以內，不要書面語，"
        "專有名詞第一次出現時用一句白話解釋。\n"
        "- 畫面要能單獨看懂（靜音觀眾只看得到畫面文字），但不要逐字重複旁白。\n"
        "- 每 2 到 8 秒換一幕，畫面類型要有變化；最重要的數字用 key_number 放大。\n"
        f"- 用 {MIN_ILLUSTRATIONS} 到 {MAX_ILLUSTRATIONS} 幕 illustration 示意圖，"
        "放在最需要「看到」才懂的地方（例如方法怎麼運作、前後差異），讓影片不只是文字。\n"
        "- 只在公式真的是關鍵想法時才用 formula，而且旁白要用白話說明它的意思。\n"
        f"- 條列（bullets）最多 3 條、每條 {MAX_BULLET_CHARS} 字以內，手機上才不會擠。\n"
        "- 每一幕的秒數要夠把旁白唸完，鉤子也一樣：中文約每秒 4 到 5 字。\n"
        "- 寫完後逐句校對旁白與畫面文字，改掉錯字、重複的字與不通順的句子。\n"
        "- 只根據原文摘要與筆記內容，不要捏造數字或筆記沒有的資訊。\n"
        f"- 用{language}撰寫，模型名稱與專有名詞可保留英文。\n\n"
        f"論文標題：{title}\n\n{notes}"
    )


def _spoken_len(text: str) -> int:
    """Rough spoken length: CJK characters and other letters/digits, punctuation and spaces not."""
    return sum(1 for ch in text if ch.isalnum())


def _display_width(text: str) -> float:
    """Width on screen in CJK characters: Latin letters, digits and symbols take about half."""
    return sum(1 if ord(ch) > 0x2E7F else 0.5 for ch in text.strip())


def _too_fast(narration: str, seconds: int) -> str:
    """A description of the problem when the narration can't be read in time, else ''."""
    if seconds <= 0:
        return "秒數不是正數"
    rate = _spoken_len(narration) / seconds
    if rate > MAX_CHARS_PER_SECOND:
        return f"太快：{_spoken_len(narration)} 字 {seconds} 秒（每秒 {rate:.1f} 字）"
    return ""


SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", _XLINK_NS)
_UNSAFE_TAGS = {"script", "foreignObject", "image", "iframe", "object", "embed", "style"}


_URL = re.compile(r"url\(\s*['\"]?\s*([^)'\"\s]*)", re.IGNORECASE)


def _external_url(value: str) -> bool:
    """Whether a value references anything but an element of the same drawing (url(#id))."""
    return any(not ref.startswith("#") for ref in _URL.findall(value))


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def sanitize_svg(svg: str) -> str:
    """The illustration with anything active or external removed: scripts, embedded documents,
    images, event handlers and links outside the drawing. Raises ValueError if it is not SVG."""
    if "<!DOCTYPE" in svg or "<!ENTITY" in svg:
        raise ValueError("SVG 不可含 DOCTYPE 或 ENTITY")
    try:
        root = ET.fromstring(svg.strip())
    except ET.ParseError as e:
        raise ValueError(f"SVG 無法解析：{e}") from e
    if _local(root.tag) != "svg":
        raise ValueError("最外層不是 <svg>")
    for parent in root.iter():
        for child in list(parent):
            if _local(child.tag) in _UNSAFE_TAGS:
                parent.remove(child)
        for attr in list(parent.attrib):
            name = _local(attr).lower()
            value = parent.attrib[attr].strip()
            external_href = name == "href" and not value.startswith("#")
            if name.startswith("on") or external_href or _external_url(value):
                del parent.attrib[attr]
    return ET.tostring(root, encoding="unicode")


def validate_script(script: VideoScript) -> list[str]:
    """Problems a render would trip over; empty when the script is usable as is."""
    problems = []
    total = script.total_seconds
    if not MIN_SECONDS <= total <= MAX_SECONDS:
        problems.append(f"總長 {total} 秒，不在 {MIN_SECONDS} 到 {MAX_SECONDS} 秒之間")
    if not MIN_SCENES <= len(script.scenes) <= MAX_SCENES:
        problems.append(f"{len(script.scenes)} 幕，不在 {MIN_SCENES} 到 {MAX_SCENES} 幕之間")
    pace = _too_fast(script.hook, script.hook_seconds)
    if pace:
        problems.append(f"鉤子旁白{pace}")
    for i, scene in enumerate(script.scenes, 1):
        if scene.duration_seconds <= 0:
            problems.append(f"第 {i} 幕秒數不是正數")
            continue
        pace = _too_fast(scene.narration, scene.duration_seconds)
        if pace:
            problems.append(f"第 {i} 幕旁白{pace}")
        if scene.visual == "bullets":
            long = [
                b for b in scene.on_screen_text.splitlines() if _display_width(b) > MAX_BULLET_CHARS
            ]
            if long:
                problems.append(f"第 {i} 幕條列超過 {MAX_BULLET_CHARS} 字：{'、'.join(long)}")
        if scene.visual == "formula" and not scene.formula.strip():
            problems.append(f"第 {i} 幕是 formula 但沒有公式")
        if scene.visual == "diagram" and not scene.diagram_steps:
            problems.append(f"第 {i} 幕是 diagram 但沒有流程步驟")
        if scene.visual == "figure":
            problems.append(f"第 {i} 幕是 figure，但還沒有論文原圖可放")
        if scene.visual == "illustration":
            try:
                sanitize_svg(scene.illustration_svg)
            except ValueError as e:
                problems.append(f"第 {i} 幕示意圖有問題：{e}")
    drawn = sum(s.visual == "illustration" for s in script.scenes)
    if drawn < MIN_ILLUSTRATIONS:
        problems.append(f"只有 {drawn} 幕示意圖，至少要 {MIN_ILLUSTRATIONS} 幕")
    return problems


class ClaudeScriptWriter:
    def __init__(self, settings: Settings) -> None:
        key = settings.anthropic_api_key
        self._client = (
            anthropic.Anthropic(api_key=key.get_secret_value()) if key else anthropic.Anthropic()
        )
        self._settings = settings
        self.model_name = settings.video_script_model

    def write(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> VideoScript:
        s = self._settings
        params: dict[str, Any] = {
            "model": s.video_script_model,
            "max_tokens": 16000,
            "messages": [
                {
                    "role": "user",
                    "content": build_prompt(title, summary, s.summary_language, abstract),
                }
            ],
            "output_config": {"effort": s.video_script_effort},
            "output_format": VideoScript,
        }
        try:
            if s.anthropic_enable_fallback:
                response = self._client.beta.messages.parse(
                    **params, betas=[FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = self._client.messages.parse(**params)
        except anthropic.AuthenticationError as e:
            raise ScriptError(
                "Claude 認證失敗：請執行 `ant auth login` 或設定 ANTHROPIC_API_KEY"
            ) from e
        except anthropic.RateLimitError as e:
            raise ScriptError("Claude API 請求太頻繁") from e
        except anthropic.APIStatusError as e:
            raise ScriptError(f"Claude API 錯誤（HTTP {e.status_code}）：{e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ScriptError("無法連線到 Claude API") from e

        if response.stop_reason == "refusal":
            raise ScriptError("模型拒絕撰寫這篇論文的腳本")
        if response.stop_reason == "max_tokens":
            raise ScriptError("腳本超過 max_tokens 上限而被截斷")
        if response.parsed_output is None:
            raise ScriptError("模型沒有回傳可解析的分鏡腳本")
        return response.parsed_output


class MockScriptWriter:
    """No API calls: builds a fixed-shape script from the stored fields. For dev and tests."""

    model_name = "mock"

    @staticmethod
    def _cut(text: Any, limit: int) -> str:
        plain = markdown_to_text(_field_text(text or "")).replace("\n", " ")
        return plain if len(plain) <= limit else plain[:limit].rstrip() + "…"

    def write(self, title: str, summary: Mapping[str, Any], abstract: str = "") -> VideoScript:
        def scene(key: str, visual: Visual, **kw: Any) -> Scene:
            return Scene(
                narration=self._cut(summary.get(key), 30),
                duration_seconds=6,
                visual=visual,
                on_screen_text=self._cut(summary.get(key), 20),
                **kw,
            )

        return VideoScript(
            hook=self._cut(summary.get("tldr") or abstract, 15),
            hook_text=self._cut(title, 12),
            hook_seconds=3,
            scenes=[
                scene("problem", "text"),
                scene("method", "diagram", diagram_steps=["輸入", "方法", "輸出"]),
                scene("results", "key_number"),
                scene(
                    "method",
                    "illustration",
                    illustration_svg=(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 800 600">'
                        '<g data-step="1"><circle cx="250" cy="300" r="80" fill="#38bdf8"/></g>'
                        '<g data-step="2"><circle cx="550" cy="300" r="80" fill="#fbbf24"/></g>'
                        "</svg>"
                    ),
                ),
                scene("why_it_matters", "text"),
            ],
            cta="完整摘要看留言連結",
            caption=self._cut(summary.get("tldr") or abstract, 100),
            hashtags=[k.replace(" ", "") for k in summary.get("keywords", [])[:5]],
        )


def get_script_writer(settings: Settings) -> ScriptWriter:
    return MockScriptWriter() if settings.summarizer == "mock" else ClaudeScriptWriter(settings)


def format_script(script: VideoScript) -> str:
    """A readable storyboard for the terminal."""
    lines = [
        f"總長約 {script.total_seconds} 秒",
        "",
        f"[0] 鉤子（{script.hook_seconds}s）｜畫面：{script.hook_text}",
    ]
    lines.append(f"    旁白：{script.hook}")
    for i, s in enumerate(script.scenes, 1):
        lines.append(f"[{i}] {s.visual}（{s.duration_seconds}s）｜畫面：{s.on_screen_text}")
        lines.append(f"    旁白：{s.narration}")
        if s.formula:
            lines.append(f"    公式：{s.formula}")
        if s.diagram_steps:
            lines.append(f"    流程：{' → '.join(s.diagram_steps)}")
        if s.figure_hint:
            lines.append(f"    原圖：{s.figure_hint}")
        if s.illustration_svg:
            steps = s.illustration_svg.count("data-step=")
            lines.append(f"    示意圖：SVG {len(s.illustration_svg)} 字元、分 {steps} 步出現")
    lines += [f"[{len(script.scenes) + 1}] 結尾（{CTA_SECONDS}s）", f"    旁白：{script.cta}", ""]
    lines += [f"說明文字：{script.caption}", " ".join(f"#{t}" for t in script.hashtags)]
    return "\n".join(lines)


def to_json(script: VideoScript) -> str:
    return json.dumps(script.model_dump(), ensure_ascii=False, indent=2)
