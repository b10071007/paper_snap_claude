import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.models import Paper
from app.services import video_assets
from app.services.video_assets import (
    LEAD_SECONDS,
    MIN_SEGMENT_SECONDS,
    PAUSE_SECONDS,
    AssetError,
    Speech,
    Word,
    azure_synthesizer,
    build_assets,
    edge_synthesizer,
    subtitle_chunks,
    time_subtitles,
)
from app.services.video_script import MockScriptWriter

SUMMARY = {
    "tldr": "隨機關掉神經元。",
    "problem": "過擬合。",
    "method": "dropout。",
    "results": "錯誤率下降。",
    "why_it_matters": "成為標準做法。",
    "keywords": ["Dropout"],
}


def _fake_tts(seconds_per_char: float):
    """Writes placeholder audio whose length follows the text, like a real voice."""

    def synthesize(texts, stems):
        speeches = []
        for text, stem in zip(texts, stems, strict=True):
            path = stem.with_suffix(".mp3")
            path.write_bytes(b"mp3")
            speeches.append(Speech(path, seconds_per_char * len(text)))
        return speeches

    return synthesize


def test_build_assets_writes_audio_and_timed_manifest(tmp_path):
    paper = Paper(id=2, arxiv_id="1207.0580", title="Dropout", source="classic")
    script = MockScriptWriter().write("Dropout", SUMMARY)
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "99.wav").write_bytes(b"stale")
    (tmp_path / "audio" / "keep.txt").write_text("not audio")

    manifest = build_assets(paper, script, tmp_path, _fake_tts(0.5), link="https://x")

    segs = manifest["segments"]
    assert [s["kind"] for s in segs] == ["hook"] + ["scene"] * len(script.scenes) + ["cta"]
    assert sorted(p.name for p in (tmp_path / "audio").iterdir()) == [
        f"{i:02d}.mp3" for i in range(len(segs))
    ] + ["keep.txt"]
    for seg in segs:
        # The narration sets each segment's length, with a floor for very short ones.
        assert seg["audio_start"] == 0
        assert (
            seg["seconds"]
            == max(MIN_SEGMENT_SECONDS, round(seg["audio_seconds"] + PAUSE_SECONDS, 2))
            or abs(seg["seconds"] - seg["audio_seconds"] - PAUSE_SECONDS) < 0.02
        )
        assert seg["subtitles"][0]["start"] == 0
    assert json.loads((tmp_path / "video.json").read_text(encoding="utf-8")) == manifest
    assert manifest["link"] == "https://x" and manifest["total_seconds"] == round(
        sum(s["seconds"] for s in segs), 2
    )


def test_build_assets_cuts_the_voices_silence_at_both_ends(tmp_path):
    paper = Paper(id=2, arxiv_id="1207.0580", title="Dropout", source="classic")
    script = MockScriptWriter().write("Dropout", SUMMARY)

    def synthesize(texts, stems):
        speeches = []
        for text, stem in zip(texts, stems, strict=True):
            path = stem.with_suffix(".mp3")
            path.write_bytes(b"mp3")
            # 0.2 s of silence, the narration spoken at 0.3 s a character, then 0.9 s.
            end = 0.2 + 0.3 * len(text)
            speeches.append(Speech(path, end + 0.9, [Word(text, 0.2, end)]))
        return speeches

    manifest = build_assets(paper, script, tmp_path, synthesize)

    for seg in manifest["segments"]:
        spoken = 0.3 * len(seg["narration"])
        assert seg["audio_start"] == pytest.approx(0.2 - LEAD_SECONDS)
        assert seg["seconds"] == pytest.approx(
            max(MIN_SEGMENT_SECONDS, spoken + LEAD_SECONDS + PAUSE_SECONDS), abs=0.01
        )
        assert seg["subtitles"][0]["start"] == 0
        assert seg["subtitles"][-1]["end"] == seg["seconds"]


def test_subtitle_chunks_merge_short_pieces_but_not_across_sentences():
    text = "大型神經網路資料一少，就會死背答案。這叫過擬合，考試就考砸。"
    assert subtitle_chunks(text) == [
        ("大型神經網路資料一少", 0),
        ("就會死背答案", 11),
        ("這叫過擬合，考試就考砸", 18),
    ]


def test_time_subtitles_follow_word_timings():
    text = "ImageNet 錯誤率從四十八點六，降到四十二點四。"
    words = [
        Word("ImageNet", 0.1, 0.51),
        Word("錯誤率", 0.51, 1.07),
        Word("從", 1.07, 1.25),
        Word("四十八點六", 1.25, 2.31),
        Word("降到", 2.42, 2.74),
        Word("四十二點四", 2.74, 3.8),
    ]
    subs = time_subtitles(text, 4.66, words)
    assert subs == [
        {"text": "ImageNet 錯誤率從四十八點六", "start": 0.0, "end": 2.42},
        {"text": "降到四十二點四", "start": 2.42, "end": 4.66},
    ]


def test_time_subtitles_without_words_spread_by_length():
    subs = time_subtitles("一二三，四五六七八九十一二三四五六", 3.0, [])
    assert [s["text"] for s in subs] == ["一二三", "四五六七八九十一二三四五六"]
    assert subs[1]["start"] == pytest.approx(3.0 * 3 / 16, abs=0.001)
    assert subs[-1]["end"] == 3.0


def test_edge_synthesizer_only_takes_taiwan_voices():
    with pytest.raises(AssetError, match="未知的語音"):
        edge_synthesizer("xiaoxiao")


def test_unusable_illustration_falls_back_to_text(tmp_path):
    paper = Paper(id=2, arxiv_id="1207.0580", title="Dropout", source="classic")
    script = MockScriptWriter().write("Dropout", SUMMARY)
    drawn = next(s for s in script.scenes if s.visual == "illustration")
    drawn.illustration_svg = "<svg><unclosed></svg>"
    manifest = build_assets(paper, script, tmp_path, _fake_tts(0.5))
    assert not any(s["visual"] == "illustration" for s in manifest["segments"])


def test_illustration_is_sanitized_in_the_manifest(tmp_path):
    paper = Paper(id=2, arxiv_id="1207.0580", title="Dropout", source="classic")
    script = MockScriptWriter().write("Dropout", SUMMARY)
    drawn = next(s for s in script.scenes if s.visual == "illustration")
    drawn.illustration_svg = drawn.illustration_svg.replace(
        "</svg>", '<script>alert(1)</script><rect onclick="x()" width="1"/></svg>'
    )
    manifest = build_assets(paper, script, tmp_path, _fake_tts(0.5))
    svg = next(s for s in manifest["segments"] if s["visual"] == "illustration")["illustration_svg"]
    assert "<script" not in svg and "onclick" not in svg and 'data-step="2"' in svg


def test_edge_synthesizer_asks_the_service_once_per_text(tmp_path, monkeypatch):
    calls = []

    class FakeCommunicate:
        def __init__(self, text, voice, **kw):
            calls.append(text)
            self.text = text

        async def stream(self):
            yield {
                "type": "WordBoundary",
                "offset": 1_000_000,
                "duration": 2_000_000,
                "text": "你好",
            }
            yield {"type": "audio", "data": b"\0" * 6000}

    monkeypatch.setattr(video_assets.edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(video_assets, "REQUEST_GAP_SECONDS", 0)
    synth = edge_synthesizer("yunjhe", 15, cache_dir=tmp_path / "cache")
    out = tmp_path / "out"
    out.mkdir()
    first = synth(["你好", "再見"], [out / "00", out / "01"])
    again = synth(["你好"], [out / "02"])
    assert calls == ["你好", "再見"]
    assert again[0].seconds == first[0].seconds == 1.0
    assert again[0].words == [Word("你好", 0.1, 0.3)] and (out / "02.mp3").exists()


def test_azure_synthesizer_needs_key_and_region():
    with pytest.raises(AssetError, match="AZURE_SPEECH_KEY"):
        azure_synthesizer("", "eastasia")
    with pytest.raises(AssetError, match="AZURE_SPEECH_REGION"):
        azure_synthesizer("k", "")
    with pytest.raises(AssetError, match="未知的語音"):
        azure_synthesizer("k", "eastasia", "xiaoxiao")


def _fake_azure(monkeypatch, reason="done"):
    """A stand-in for the Speech SDK's synthesizer; returns the SSML it was asked to speak."""
    import azure.cognitiveservices.speech as speechsdk

    asked = []

    class Event:
        def __init__(self):
            self.handlers = []

        def connect(self, fn):
            self.handlers.append(fn)

    class FakeSynthesizer:
        def __init__(self, speech_config, audio_config):
            self.synthesis_word_boundary = Event()

        def speak_ssml_async(self, ssml):
            asked.append(ssml)
            word = speechsdk.SpeechSynthesisBoundaryType.Word
            punct = speechsdk.SpeechSynthesisBoundaryType.Punctuation
            for fn in self.synthesis_word_boundary.handlers:
                fn(
                    SimpleNamespace(
                        boundary_type=word,
                        audio_offset=1_000_000,
                        duration=timedelta(seconds=0.2),
                        text="你好",
                    )
                )
                fn(
                    SimpleNamespace(
                        boundary_type=punct,
                        audio_offset=3_000_000,
                        duration=timedelta(0),
                        text="，",
                    )
                )
            done = speechsdk.ResultReason.SynthesizingAudioCompleted
            result = SimpleNamespace(
                reason=done if reason == "done" else speechsdk.ResultReason.Canceled,
                audio_data=b"\0" * 6000,
                audio_duration=timedelta(seconds=1),
                cancellation_details=SimpleNamespace(error_details="401 Unauthorized"),
            )
            return SimpleNamespace(get=lambda: result)

    monkeypatch.setattr(speechsdk, "SpeechSynthesizer", FakeSynthesizer)
    return asked


def test_azure_synthesizer_speaks_ssml_with_word_timings(tmp_path, monkeypatch):
    asked = _fake_azure(monkeypatch)
    synth = azure_synthesizer("k", "eastasia", "yunjhe", 15, cache_dir=tmp_path / "cache")
    out = tmp_path / "out"
    out.mkdir()
    first = synth(["你好 <AI> & 我"], [out / "00"])
    again = synth(["你好 <AI> & 我"], [out / "01"])
    assert len(asked) == 1  # cached after the first time
    assert 'name="zh-TW-YunJheNeural"' in asked[0] and 'rate="+15%"' in asked[0]
    assert "你好 &lt;AI&gt; &amp; 我" in asked[0]
    assert first[0].seconds == again[0].seconds == 1.0
    assert again[0].words == [Word("你好", 0.1, 0.3)]  # punctuation boundaries left out
    assert (out / "01.mp3").read_bytes() == b"\0" * 6000


def test_azure_synthesizer_reports_a_cancelled_synthesis(tmp_path, monkeypatch):
    _fake_azure(monkeypatch, reason="cancelled")
    synth = azure_synthesizer("bad", "eastasia")
    with pytest.raises(AssetError, match="401 Unauthorized"):
        synth(["你好"], [tmp_path / "00"])
