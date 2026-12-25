"""Facebook Page posts: plain-text formatting of a summary and publishing via the Graph API."""

import logging
import re
from collections.abc import Mapping
from typing import Any

import httpx

GRAPH_URL = "https://graph.facebook.com"

logger = logging.getLogger(__name__)


class FacebookError(Exception):
    pass


def publish(
    page_id: str, token: str, message: str, link: str | None = None, version: str = "v23.0"
) -> str:
    """Publish a post on the Page's feed and return the new post id.

    No retries: if the request reached Facebook but the response was lost, a retry would post
    twice. A failed run leaves the paper unposted, so the next run tries again.
    """
    data = {"message": message, "access_token": token}
    if link:
        data["link"] = link
    try:
        resp = httpx.post(f"{GRAPH_URL}/{version}/{page_id}/feed", data=data, timeout=30)
    except httpx.HTTPError as e:
        raise FacebookError(f"Facebook 發文失敗（{type(e).__name__}: {e}）") from e
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code != 200 or "id" not in body:
        err = body.get("error") or {}
        detail = err.get("message") or f"HTTP {resp.status_code}"
        raise FacebookError(f"Facebook 發文失敗（{detail}）")
    return body["id"]


def publish_via_webhook(url: str, message: str, link: str | None = None) -> str:
    """Hand the post to a webhook (e.g. Make) that publishes it; return the post id it reports.

    The webhook should reply with JSON {"id": "<post id>"} ({"post_id": ...} also works). A 2xx
    reply without an id (e.g. Make's default "Accepted" when the scenario has no Webhook response
    module, is turned off and only queues the call, or its Facebook step failed) is an error: the
    paper stays unposted, so check the page before posting it again, since the post may still have
    gone out. No retries, for the same reason as publish().
    """
    payload = {"message": message, "link": link or ""}
    try:
        resp = httpx.post(url, json=payload, timeout=60)
    except httpx.HTTPError as e:
        raise FacebookError(f"Webhook 發文失敗（{type(e).__name__}）") from e
    if not resp.is_success:
        raise FacebookError(f"Webhook 發文失敗（HTTP {resp.status_code}: {resp.text[:200]}）")
    try:
        body = resp.json()
    except ValueError:
        body = None
    post_id = (body.get("id") or body.get("post_id")) if isinstance(body, dict) else None
    if post_id:
        return str(post_id)
    logger.warning(
        "Webhook 回應沒有 id（HTTP %s，Content-Type %s）：%r",
        resp.status_code,
        resp.headers.get("content-type", "-"),
        resp.text[:500],
    )
    raise FacebookError(
        f"Webhook 回應沒有貼文 id（HTTP {resp.status_code}: {resp.text[:200]}），"
        "請到粉專確認是否已發出、再查 Make 的執行紀錄"
    )


# ---------- formatting ----------

# Facebook shows text as is: no Markdown, no LaTeX. These turn the summary's Markdown + math
# into readable plain text.

_SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "Pi": "Π",
    "times": "×", "cdot": "·", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "neq": "≠",
    "ne": "≠", "approx": "≈", "sim": "~", "to": "→", "rightarrow": "→", "leftarrow": "←",
    "Rightarrow": "⇒", "infty": "∞", "sum": "Σ", "prod": "Π", "int": "∫", "partial": "∂",
    "nabla": "∇", "in": "∈", "pm": "±", "sqrt": "√", "propto": "∝", "ll": "≪", "gg": "≫",
    "ldots": "…", "cdots": "…", "dots": "…", "log": "log", "exp": "exp", "max": "max",
    "min": "min", "arg": "arg", "softmax": "softmax",
}  # fmt: skip
_SQRT = re.compile(r"\\sqrt\{([^{}]*)\}")
_FRAC = re.compile(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}")
_WRAPPER = re.compile(r"\\(?:text|textbf|textit|mathrm|mathbf|mathit|mathcal|mathbb|operatorname"
                      r"|boldsymbol|hat|bar|tilde|vec)\{([^{}]*)\}")  # fmt: skip
_COMMAND = re.compile(r"\\([A-Za-z]+)")
_DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.S)
# Like pandoc: no space just inside the dollars, so "$5 and $10" is left alone.
_INLINE_MATH = re.compile(r"\$(?!\s)([^$\n]+?)(?<!\s)\$")


def latex_to_text(tex: str) -> str:
    """Best-effort plain text for a LaTeX math snippet: \\alpha -> α, \\frac{a}{b} -> a/b."""
    s = tex.strip()
    for _ in range(3):  # nested wrappers / fractions
        s = _WRAPPER.sub(r"\1", s)
        s = _SQRT.sub(r"√(\1)", s)
        s = _FRAC.sub(r"(\1)/(\2)", s)
    s = s.replace("\\left", "").replace("\\right", "").replace("\\,", " ").replace("\\;", " ")
    s = s.replace("\\{", "{").replace("\\}", "}").replace("\\%", "%")
    s = _COMMAND.sub(lambda m: _SYMBOLS.get(m.group(1), m.group(1)), s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def markdown_to_text(md: str) -> str:
    """Plain text for a summary field: strips Markdown syntax and converts LaTeX math."""
    s = _DISPLAY_MATH.sub(lambda m: latex_to_text(m.group(1)), md)
    s = _INLINE_MATH.sub(lambda m: latex_to_text(m.group(1)), s)
    lines = []
    for line in s.splitlines():
        stripped = line.strip()
        if re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", stripped):
            continue  # table separator row
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            line = " / ".join(c for c in cells if c)
        line = re.sub(r"^\s*#{1,6}\s+", "", line)  # headings
        line = re.sub(r"^\s*>\s?", "", line)  # quotes
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)  # bullets
        lines.append(line)
    s = "\n".join(lines)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)  # links / images -> text
    s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)  # bold
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", s)  # italic
    s = s.replace("`", "")
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def hashtag(keyword: str) -> str | None:
    tag = re.sub(r"[^\w]", "", keyword)
    return f"#{tag}" if tag else None


POST_SECTIONS = (("problem", "1. 問題"), ("method", "2. 方法"), ("conclusion", "3. 結論"))


def format_post(
    title: str,
    digest: Mapping[str, Any],
    link: str,
    heading: str,
    keywords: list[str] | None = None,
) -> str:
    """The post text: heading, condensed abstract, the three sections, link and hashtags."""
    sections = [
        f"{label}\n{markdown_to_text(digest[key])}"
        for key, label in POST_SECTIONS
        if digest.get(key)
    ]
    parts = [f"📄 {heading}｜{title}"]
    if digest.get("abstract"):
        parts.append(f"論文摘要：{markdown_to_text(digest['abstract'])}")
    parts.extend(sections)
    parts.append(f"論文連結：{link}")
    tags = [t for t in (hashtag(k) for k in keywords or []) if t]
    if tags:
        parts.append(" ".join(dict.fromkeys(tags)))
    return "\n\n".join(parts)
