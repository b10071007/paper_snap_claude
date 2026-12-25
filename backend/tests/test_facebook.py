from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from app.jobs import build_facebook_post, next_facebook_paper, run_facebook_job
from app.models import ClassicPaper, Paper
from app.services import facebook
from app.services.facebook import FacebookError, latex_to_text, markdown_to_text
from app.services.post_digest import DigestError, MockDigester, PostDigest, build_prompt

# The real function: conftest's autouse no_network fixture replaces the module attribute.
real_publish = facebook.publish
real_publish_via_webhook = facebook.publish_via_webhook

SUMMARY = {
    "tldr": "用 **自注意力** 取代 RNN，複雜度 $O(n^2 \\cdot d)$。",
    "problem": "p",
    "method": "m",
    "key_points": ["- 只用 attention", "BLEU 提升 $\\approx 2$ 分"],
    "results": "r",
    "limitations": "l",
    "why_it_matters": "成為 [Transformer](https://x) 時代的基礎。",
    "keywords": ["Transformer", "self-attention", "機器翻譯", "Transformer"],
}


@pytest.fixture
def fb_settings(settings):
    return settings.model_copy(
        update={
            "facebook_page_id": "123",
            "facebook_page_token": SecretStr("tok"),
            "site_url": None,
        }
    )


def _paper(session, arxiv_id, *, source="latest", summary=SUMMARY, age_days=0, **kw):
    p = Paper(
        arxiv_id=arxiv_id,
        title=f"Paper {arxiv_id}",
        source=source,
        summary=summary,
        abs_url=f"https://arxiv.org/abs/{arxiv_id}",
        created_at=datetime.now(UTC) - timedelta(days=age_days),
        **kw,
    )
    session.add(p)
    session.commit()
    return p


def _capture(monkeypatch, post_id="123_999"):
    calls = []

    def fake(page_id, token, message, link=None, version="v23.0"):
        calls.append({"page_id": page_id, "token": token, "message": message, "link": link})
        return post_id

    monkeypatch.setattr(facebook, "publish", fake)
    return calls


# ---------- formatting ----------


def test_latex_to_text():
    assert latex_to_text(r"O(n^2 \cdot d)") == "O(n^2 · d)"
    assert latex_to_text(r"\frac{QK^T}{\sqrt{d_k}}") == "(QK^T)/(√(d_k))"
    assert latex_to_text(r"\mathcal{L} = \sum_i \alpha_i") == "L = Σ_i α_i"


def test_markdown_to_text_strips_syntax_and_math():
    md = (
        "## 標題\n\n**粗體** 與 *斜體*、`code`、[連結](https://x)\n\n"
        "- 項目 $\\beta$\n\n$$E = mc^2$$"
    )
    assert markdown_to_text(md) == "標題\n\n粗體 與 斜體、code、連結\n\n• 項目 β\n\nE = mc^2"


def test_markdown_tables_and_dollar_amounts():
    md = "| 模型 | BLEU |\n|---|:---:|\n| Base | 27.3 |\n\n花了 $5 和 $10"
    assert markdown_to_text(md) == "模型 / BLEU\nBase / 27.3\n\n花了 $5 和 $10"


class FakeDigester:
    model_name = "fake"

    def __init__(self):
        self.calls = 0

    def digest(self, title, summary, abstract=""):
        self.calls += 1
        self.abstract = abstract
        return PostDigest(
            abstract="提出 **Transformer**。",
            problem="RNN 難以平行化。",
            method="只用 **自注意力**，$O(n^2)$。",
            conclusion="BLEU 更高。",
        )


def test_format_post(session, fb_settings):
    paper = _paper(session, "1706.03762", abstract="We propose the Transformer.")
    digester = FakeDigester()
    text = build_facebook_post(session, paper, fb_settings, digester)
    assert digester.abstract == "We propose the Transformer."
    assert text == (
        "📄 每日最新 AI 論文｜Paper 1706.03762\n\n"
        "論文摘要：提出 Transformer。\n\n"
        "1. 問題\nRNN 難以平行化。\n\n"
        "2. 方法\n只用 自注意力，O(n^2)。\n\n"
        "3. 結論\nBLEU 更高。\n\n"
        "論文連結：https://arxiv.org/abs/1706.03762\n\n"
        "#Transformer #selfattention #機器翻譯"
    )


def test_digest_is_cached_on_the_paper(session, fb_settings):
    paper = _paper(session, "a")
    digester = FakeDigester()
    first = build_facebook_post(session, paper, fb_settings, digester)
    second = build_facebook_post(session, paper, fb_settings, digester)
    assert first == second and digester.calls == 1
    assert paper.fb_digest["problem"] == "RNN 難以平行化。"


def test_digest_without_abstract_section_is_rewritten(session, fb_settings):
    paper = _paper(session, "a", fb_digest={"problem": "舊", "method": "舊", "conclusion": "舊"})
    digester = FakeDigester()
    text = build_facebook_post(session, paper, fb_settings, digester)
    assert digester.calls == 1 and "論文摘要：提出 Transformer。" in text


def test_digest_failure_fails_the_job_without_posting(session, fb_settings, monkeypatch):
    paper = _paper(session, "a")
    calls = _capture(monkeypatch)

    class Broken:
        model_name = "broken"

        def digest(self, title, summary, abstract=""):
            raise DigestError("Claude API 請求太頻繁")

    run = run_facebook_job(session, fb_settings, digester=Broken())
    assert run.status == "failed" and "貼文濃縮失敗" in run.message
    assert calls == [] and paper.fb_post_id is None and paper.fb_digest is None


def test_mock_digester_and_prompt():
    digest = MockDigester().digest("T", SUMMARY)
    assert digest.problem == "p" and digest.method == "m" and digest.conclusion == "r"
    assert digest.abstract.startswith("用 自注意力 取代 RNN")
    prompt = build_prompt("Attention", SUMMARY, "繁體中文", "We  propose\nthe Transformer.")
    assert "論文標題：Attention" in prompt and "## 方法\nm" in prompt
    assert "## 原文摘要\nWe propose the Transformer." in prompt
    assert "**" not in prompt.split("論文標題")[1]  # notes are passed as plain text


def test_classic_heading_and_site_link(session, fb_settings):
    paper = _paper(session, "1706.03762", source="classic")
    session.add(
        ClassicPaper(
            position=42, title="t", year=2017, topic="NLP", status="done", paper_id=paper.id
        )
    )
    session.commit()
    settings = fb_settings.model_copy(update={"site_url": "https://papers.example.com/"})
    text = build_facebook_post(session, paper, settings)
    assert text.startswith("📄 365 經典論文 #42｜Paper 1706.03762 (2017)")
    assert f"https://papers.example.com/papers/{paper.id}" in text


# ---------- job ----------


def test_posts_newest_unposted_and_records_it(session, fb_settings, monkeypatch):
    _paper(session, "old", age_days=3)
    newest = _paper(session, "new", age_days=0)
    _paper(session, "posted", age_days=-1, fb_post_id="x")  # newer, but already posted
    _paper(session, "nosummary", age_days=-1, summary=None)
    calls = _capture(monkeypatch)

    run = run_facebook_job(session, fb_settings)

    assert run.job == "facebook" and run.status == "success" and run.paper_id == newest.id
    assert calls[0]["page_id"] == "123" and calls[0]["token"] == "tok"
    assert calls[0]["link"] == "https://arxiv.org/abs/new"
    assert newest.fb_post_id == "123_999" and newest.fb_posted_at is not None
    assert next_facebook_paper(session).arxiv_id == "old"


def test_skips_when_not_configured_or_nothing_left(session, settings, fb_settings, monkeypatch):
    _paper(session, "a")
    calls = _capture(monkeypatch)
    run = run_facebook_job(session, settings)  # no page id / token
    assert run.status == "skipped" and "FACEBOOK_PAGE_ID" in run.message
    run_facebook_job(session, fb_settings)
    run = run_facebook_job(session, fb_settings)
    assert run.status == "skipped" and len(calls) == 1


def test_specific_paper_and_already_posted(session, fb_settings, monkeypatch):
    first = _paper(session, "a", age_days=1)
    _paper(session, "b")
    _capture(monkeypatch)
    assert run_facebook_job(session, fb_settings, paper_id=first.id).paper_id == first.id
    run = run_facebook_job(session, fb_settings, paper_id=first.id)
    assert run.status == "failed" and "已經發佈過" in run.message


def test_repost_replaces_post_id(session, fb_settings, monkeypatch):
    paper = _paper(session, "a", fb_post_id="123_old")
    calls = _capture(monkeypatch, post_id="123_new")
    run = run_facebook_job(session, fb_settings, paper_id=paper.id, repost=True)
    assert run.status == "success" and "取代 123_old" in run.message
    assert len(calls) == 1 and paper.fb_post_id == "123_new"


def test_publish_failure_leaves_paper_unposted(session, fb_settings, monkeypatch):
    paper = _paper(session, "a")

    def boom(*args, **kwargs):
        raise FacebookError("Facebook 發文失敗（Invalid OAuth access token）")

    monkeypatch.setattr(facebook, "publish", boom)
    run = run_facebook_job(session, fb_settings)
    assert run.status == "failed" and "Invalid OAuth" in run.message
    session.refresh(paper)
    assert paper.fb_post_id is None


# ---------- Graph API client ----------


def test_publish_request_and_errors(monkeypatch):
    seen = {}

    def fake_post(url, data, timeout):
        seen.update(url=url, data=data)
        return httpx.Response(200, json={"id": "123_456"})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert real_publish("123", "tok", "hi", "https://x", "v23.0") == "123_456"
    assert seen["url"] == "https://graph.facebook.com/v23.0/123/feed"
    assert seen["data"] == {"message": "hi", "access_token": "tok", "link": "https://x"}

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, data, timeout: httpx.Response(
            400, json={"error": {"message": "Invalid OAuth access token."}}
        ),
    )
    with pytest.raises(FacebookError, match="Invalid OAuth"):
        real_publish("123", "tok", "hi")


# ---------- webhook (e.g. Make) ----------


def test_webhook_takes_precedence(session, fb_settings, monkeypatch):
    paper = _paper(session, "a")
    settings = fb_settings.model_copy(
        update={"facebook_webhook_url": SecretStr("https://hook.example/abc")}
    )
    calls = []

    def fake(url, message, link=None):
        calls.append((url, link))
        return "123_777"

    monkeypatch.setattr(facebook, "publish_via_webhook", fake)
    run = run_facebook_job(session, settings)
    assert run.status == "success" and paper.fb_post_id == "123_777"
    assert calls == [("https://hook.example/abc", "https://arxiv.org/abs/a")]


def test_webhook_reply_without_post_id_leaves_paper_unposted(session, fb_settings, monkeypatch):
    paper = _paper(session, "a")
    settings = fb_settings.model_copy(
        update={"facebook_webhook_url": SecretStr("https://hook.example/abc")}
    )
    monkeypatch.setattr(
        httpx, "post", lambda url, json, timeout: httpx.Response(200, text="Accepted")
    )
    monkeypatch.setattr(facebook, "publish_via_webhook", real_publish_via_webhook)
    run = run_facebook_job(session, settings)
    assert run.status == "failed" and "沒有貼文 id" in run.message
    assert paper.fb_post_id is None and paper.fb_posted_at is None


def test_webhook_only_is_enabled(settings):
    assert not settings.facebook_enabled
    with_hook = settings.model_copy(update={"facebook_webhook_url": SecretStr("https://h")})
    assert with_hook.facebook_enabled


def test_publish_via_webhook_responses(monkeypatch, caplog):
    seen = {}

    def reply(response):
        def fake_post(url, json, timeout):
            seen.update(url=url, json=json)
            return response

        monkeypatch.setattr(httpx, "post", fake_post)

    reply(httpx.Response(200, json={"id": "123_456"}))
    assert real_publish_via_webhook("https://h", "hi", "https://x") == "123_456"
    assert seen == {"url": "https://h", "json": {"message": "hi", "link": "https://x"}}

    reply(httpx.Response(200, json={"post_id": "123_789"}))
    assert real_publish_via_webhook("https://h", "hi") == "123_789"

    # No post id (Make without a Webhook response module, or its Facebook step failed): an
    # error, so the paper is not recorded as posted.
    reply(httpx.Response(200, text="Accepted"))
    with pytest.raises(FacebookError, match="沒有貼文 id"):
        real_publish_via_webhook("https://h", "hi")
    assert "Webhook 回應沒有 id" in caplog.text and "'Accepted'" in caplog.text

    caplog.clear()
    reply(httpx.Response(200, json={"ID": "123_456"}))  # wrong key: logged, not used
    with pytest.raises(FacebookError):
        real_publish_via_webhook("https://h", "hi")
    assert '{"ID":"123_456"}' in caplog.text

    reply(httpx.Response(410, text="There is no scenario listening for this webhook."))
    with pytest.raises(FacebookError, match="HTTP 410"):
        real_publish_via_webhook("https://h", "hi")


# ---------- posting slots ----------


def test_next_paper_by_source(session):
    old_latest = _paper(session, "l-old", age_days=5)
    new_latest = _paper(session, "l-new", age_days=0)
    c5 = _paper(session, "c5", source="classic", age_days=4)
    c6 = _paper(session, "c6", source="classic", age_days=-1)  # newest overall
    c4 = _paper(session, "c4", source="classic", age_days=6, fb_post_id="done")
    for pos, p in [(4, c4), (5, c5), (6, c6)]:
        session.add(
            ClassicPaper(position=pos, title=p.arxiv_id, year=2013, topic="t", paper_id=p.id)
        )
    session.commit()

    assert next_facebook_paper(session, "classic") == c5  # list order, not newest
    assert next_facebook_paper(session, "latest") == new_latest
    assert next_facebook_paper(session) == c6
    new_latest.fb_post_id = "x"
    session.commit()
    assert next_facebook_paper(session, "latest") == old_latest


def test_scheduler_has_two_facebook_slots(fb_settings):
    from app.scheduler import create_scheduler

    jobs = {j.id: j for j in create_scheduler(fb_settings).get_jobs()}
    assert {"facebook_classic", "facebook_latest"} <= jobs.keys()
    assert "facebook" not in jobs
