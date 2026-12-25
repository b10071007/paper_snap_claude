import pytest

from app.jobs import JobError, paper_video_script
from app.models import Paper
from app.services.video_script import (
    MockScriptWriter,
    Scene,
    ScriptError,
    VideoScript,
    build_prompt,
    format_script,
    sanitize_svg,
    validate_script,
)

SUMMARY = {
    "tldr": "用自注意力取代 RNN，複雜度 $O(n^2 \\cdot d)$。",
    "problem": "RNN 難以平行化。",
    "method": "只用 attention。",
    "key_points": ["多頭注意力", "位置編碼"],
    "results": "BLEU 提升 2 分。",
    "limitations": "l",
    "why_it_matters": "成為大型語言模型的基礎。",
    "keywords": ["Transformer", "self attention"],
}


def _paper(session, summary=SUMMARY, **kw):
    p = Paper(
        arxiv_id="1706.03762",
        title="Attention Is All You Need",
        source="classic",
        summary=summary,
        abstract="We propose the Transformer.",
        **kw,
    )
    session.add(p)
    session.commit()
    return p


DRAWING = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600"><circle r="9"/></svg>'


def _script(*durations, **scene_kw) -> VideoScript:
    # The first two scenes are illustrations, so a script is valid unless a test breaks it.
    scenes = [
        Scene(
            narration="n",
            duration_seconds=d,
            visual="illustration" if i < 2 else "text",
            illustration_svg=DRAWING if i < 2 else "",
            on_screen_text="t",
            **scene_kw,
        )
        for i, d in enumerate(durations)
    ]
    return VideoScript(
        hook="h", hook_text="h", hook_seconds=2, scenes=scenes, cta="c", caption="c", hashtags=[]
    )


class CountingWriter(MockScriptWriter):
    def __init__(self):
        self.calls = 0

    def write(self, title, summary, abstract=""):
        self.calls += 1
        return super().write(title, summary, abstract)


def test_prompt_includes_abstract_and_key_points_but_not_limitations():
    prompt = build_prompt("T", SUMMARY, "繁體中文", "We   propose\nthe Transformer.")
    assert "We propose the Transformer." in prompt
    assert "- 多頭注意力" in prompt and "$O(n^2 \\cdot d)$" in prompt
    assert "## 限制" not in prompt and "用繁體中文撰寫" in prompt


def test_script_is_cached_on_the_paper(session, settings):
    paper = _paper(session)
    writer = CountingWriter()
    first = paper_video_script(session, paper, settings, writer)
    second = paper_video_script(session, paper, settings, writer)
    assert first == second and writer.calls == 1
    assert paper.video_script["scenes"][1]["visual"] == "diagram"


def test_regenerate_writes_it_again(session, settings):
    paper = _paper(session)
    writer = CountingWriter()
    paper_video_script(session, paper, settings, writer)
    paper_video_script(session, paper, settings, writer, regenerate=True)
    assert writer.calls == 2


def test_paper_without_summary_is_refused(session, settings):
    paper = _paper(session, summary=None)
    with pytest.raises(JobError, match="還沒有摘要"):
        paper_video_script(session, paper, settings, CountingWriter())


def test_writer_failure_keeps_nothing(session, settings):
    class Broken:
        model_name = "broken"

        def write(self, title, summary, abstract=""):
            raise ScriptError("boom")

    paper = _paper(session)
    with pytest.raises(JobError, match="boom"):
        paper_video_script(session, paper, settings, Broken())
    assert paper.video_script is None


def test_validate_script_flags_length_and_missing_visual_data():
    assert validate_script(_script(6, 6, 6, 6, 6)) == []
    assert "總長" in validate_script(_script(3))[0]
    assert any("總長" in p for p in validate_script(_script(8, 8, 8, 8, 8, 8, 8)))
    assert any("8 幕" in p for p in validate_script(_script(*[4] * 8)))
    assert any("4 幕" in p for p in validate_script(_script(6, 6, 6, 6)))
    problems = validate_script(
        VideoScript(
            hook="h",
            hook_text="h",
            hook_seconds=2,
            cta="c",
            caption="c",
            hashtags=[],
            scenes=[
                Scene(narration="n", duration_seconds=15, visual="formula", on_screen_text="t"),
                Scene(narration="n", duration_seconds=15, visual="diagram", on_screen_text="t"),
            ],
        )
    )
    assert any("沒有公式" in p for p in problems) and any("流程步驟" in p for p in problems)


def test_format_script_lists_every_scene():
    script = MockScriptWriter().write("Attention Is All You Need", SUMMARY)
    text = format_script(script)
    assert f"總長約 {script.total_seconds} 秒" in text
    assert "流程：輸入 → 方法 → 輸出" in text and "#Transformer #selfattention" in text


def test_validate_script_flags_rushed_narration_and_long_bullets():
    script = _script(6, 6, 6, 6, 6)
    script.hook = "訓練時故意弄壞一半大腦？"  # 11 characters in 2 seconds
    script.scenes[0].visual = "bullets"
    script.scenes[0].on_screen_text = "短條列\nMNIST 160→110\nImageNet 勝過競賽冠軍 47.2%"
    script.scenes[1].narration = "一" * 40  # 40 characters in 6 seconds
    problems = validate_script(script)
    assert any(p.startswith("鉤子旁白太快") for p in problems)
    assert any(p.startswith("第 2 幕旁白太快") for p in problems)
    assert any(
        "第 1 幕條列超過" in p and "ImageNet" in p and "短條列" not in p and "MNIST" not in p
        for p in problems
    )
    script.hook_seconds = 3
    assert not any(p.startswith("鉤子") for p in validate_script(script))


def test_script_cached_without_hook_seconds_still_loads(session, settings):
    script = MockScriptWriter().write("T", SUMMARY).model_dump()
    del script["hook_seconds"]
    paper = _paper(session, video_script=script)
    writer = CountingWriter()
    loaded = paper_video_script(session, paper, settings, writer)
    assert loaded.hook_seconds == 2 and writer.calls == 0


def test_validate_script_wants_illustrations_and_no_figures():
    script = _script(6, 6, 6, 6, 6)
    script.scenes[0].visual = "text"
    script.scenes[1].illustration_svg = "<div>not svg</div>"
    script.scenes[2].visual = "figure"
    problems = validate_script(script)
    assert any("只有 1 幕示意圖" in p for p in problems)
    assert any("第 2 幕示意圖有問題" in p for p in problems)
    assert any("第 3 幕是 figure" in p for p in problems)


def test_sanitize_svg_removes_active_and_external_content():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        "<script>alert(1)</script><foreignObject><div/></foreignObject>"
        '<g data-step="1" onload="x()"><circle r="5" fill="url(#grad)"/></g>'
        '<use xlink:href="https://evil.example/a.svg#x"/><use href="#ok"/>'
        '<rect style="fill:url(https://evil.example/x)"/></svg>'
    )
    clean = sanitize_svg(svg)
    for bad in ("<script", "foreignObject", "onload", "evil.example"):
        assert bad not in clean
    assert 'data-step="1"' in clean and 'fill="url(#grad)"' in clean and 'href="#ok"' in clean
    assert clean.startswith("<svg") and "ns0:" not in clean


def test_sanitize_svg_rejects_non_svg_and_entities():
    with pytest.raises(ValueError):
        sanitize_svg("<div/>")
    with pytest.raises(ValueError):
        sanitize_svg('<!DOCTYPE x [<!ENTITY a "b">]><svg/>')
