"""Turn a paper's video script into the render inputs: narration audio and a timed manifest.

The manifest (video.json) is what the Remotion project in video/ renders: one segment per
spoken part (hook, scenes, call to action), each with its audio file, its length in seconds
(stretched when the narration takes longer than the script planned) and its subtitles, timed
by the voice's word boundaries.

Text-to-speech, the same Microsoft neural voices either way:
- edge-tts (edge_synthesizer): through Edge's read-aloud service. Free and without a key, but
  unofficial: it rate-limits, sometimes for hours, and may stop working.
- Azure Speech (azure_synthesizer): the official service; needs a Speech resource's key and
  region, with a free monthly allowance.
"""

import asyncio
import hashlib
import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import edge_tts

from app.models import Paper
from app.services.video_script import CTA_SECONDS, VideoScript, sanitize_svg

# Taiwan Mandarin voices only.
TAIWAN_VOICES = {
    "yunjhe": "zh-TW-YunJheNeural",  # 雲哲，男聲
    "hsiaochen": "zh-TW-HsiaoChenNeural",  # 曉臻，女聲
    "hsiaoyu": "zh-TW-HsiaoYuNeural",  # 曉雨，女聲
}
DEFAULT_VOICE = "yunjhe"
# Silence after each segment's last spoken word before the next one starts. The voice's
# own silence at either end of a clip is cut (see spoken_span).
PAUSE_SECONDS = 0.15
# Kept before the first word, so its onset is not clipped.
LEAD_SECONDS = 0.05
# A segment stays up at least this long, even when its narration is shorter.
MIN_SEGMENT_SECONDS = 2.5
# edge-tts always answers audio-24khz-48kbitrate-mono-mp3: constant bit rate, so the
# length follows from the size.
_MP3_BYTES_PER_SECOND = 48_000 / 8
# edge-tts word offsets and durations are in 100-nanosecond ticks.
_TICKS_PER_SECOND = 10_000_000

# The service rate-limits by refusing connections: pause between requests, wait longer
# before each retry of a segment (the last attempt's error is raised), and cache every
# narration so a run that failed halfway asks only for what is still missing.
REQUEST_GAP_SECONDS = 1.5
RETRY_DELAYS = (5, 30, 0)

MAX_SUBTITLE_CHARS = 16
_PIECE = re.compile(r"[^。！？；，、,.!?;]+[。！？；，、,.!?;]*")


class AssetError(Exception):
    pass


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Speech:
    path: Path
    seconds: float
    words: list[Word] = field(default_factory=list)


# (texts, paths without suffix) -> one audio file and its timing per text
Synthesize = Callable[[list[str], list[Path]], list[Speech]]


def spoken_span(speech: Speech) -> tuple[float, float]:
    """(start, end) seconds of the speech within its clip, without the silence the voice
    leaves before the first word and after the last; the whole clip without word timings."""
    if not speech.words:
        return 0.0, speech.seconds
    start = max(0.0, speech.words[0].start - LEAD_SECONDS)
    end = min(speech.seconds, max(speech.words[-1].end, start))
    return start, end


def _cached_synthesizer(
    engine: str,
    cache_key: Callable[[str], str],
    speak: Callable[[str, Path], Speech],
    cache_dir: Path | None,
    gap_seconds: float = 0.0,
) -> Synthesize:
    """A Synthesize from speak(text, path), which writes one MP3 and returns its timing.

    With cache_dir, each text (as cache_key names it) is spoken once and reused after: a run
    that failed halfway asks only for what is still missing. gap_seconds spaces real requests.
    """

    def cached(text: str) -> tuple[Path, Path] | None:
        if cache_dir is None:
            return None
        key = hashlib.sha256(cache_key(text).encode()).hexdigest()[:20]
        return cache_dir / f"{key}.mp3", cache_dir / f"{key}.json"

    def synthesize(texts: list[str], paths: list[Path]) -> list[Speech]:
        speeches = []
        requested = False
        for text, stem in zip(texts, paths, strict=True):
            path = stem.with_suffix(".mp3")
            hit = cached(text)
            if hit and hit[0].exists() and hit[1].exists():
                shutil.copyfile(hit[0], path)
                meta = json.loads(hit[1].read_text(encoding="utf-8"))
                words = [Word(**w) for w in meta["words"]]
                speeches.append(Speech(path, meta["seconds"], words))
                continue
            if requested and gap_seconds:
                time.sleep(gap_seconds)
            requested = True
            try:
                speech = speak(text, path)
            except AssetError:
                raise
            except Exception as e:  # the engines raise their own and their transports' errors
                raise AssetError(f"{engine} 語音合成失敗：{e}") from e
            if hit:
                hit[0].parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, hit[0])
                meta = {"seconds": speech.seconds, "words": [vars(w) for w in speech.words]}
                hit[1].write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            speeches.append(speech)
        return speeches

    return synthesize


def _voice_name(voice: str) -> str:
    if voice not in TAIWAN_VOICES:
        raise AssetError(f"未知的語音 {voice}，可用：{'、'.join(TAIWAN_VOICES)}")
    return TAIWAN_VOICES[voice]


def edge_synthesizer(
    voice: str = DEFAULT_VOICE, rate: int = 0, cache_dir: Path | None = None
) -> Synthesize:
    """Text-to-speech with a Taiwan voice of edge-tts. rate: percent faster (+) or slower (-)."""
    name = _voice_name(voice)

    async def speak_once(text: str, path: Path) -> Speech:
        communicate = edge_tts.Communicate(text, name, rate=f"{rate:+d}%", boundary="WordBoundary")
        audio = bytearray()
        words = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio += chunk["data"]
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / _TICKS_PER_SECOND
                end = start + chunk["duration"] / _TICKS_PER_SECOND
                words.append(Word(chunk["text"], round(start, 3), round(end, 3)))
        path.write_bytes(audio)
        return Speech(path, len(audio) / _MP3_BYTES_PER_SECOND, words)

    async def speak_retrying(text: str, path: Path) -> Speech:
        # The service sometimes drops a connection before any audio; a moment later it answers.
        for attempt, delay in enumerate(RETRY_DELAYS):
            try:
                return await speak_once(text, path)
            except Exception:
                if attempt == len(RETRY_DELAYS) - 1:
                    raise
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    return _cached_synthesizer(
        "edge-tts",
        lambda text: f"{name}|{rate}|{text}",
        lambda text, path: asyncio.run(speak_retrying(text, path)),
        cache_dir,
        REQUEST_GAP_SECONDS,
    )


def azure_synthesizer(
    key: str,
    region: str,
    voice: str = DEFAULT_VOICE,
    rate: int = 0,
    cache_dir: Path | None = None,
) -> Synthesize:
    """Text-to-speech with a Taiwan voice of Azure Speech. rate: percent faster (+) or slower (-).

    key and region are those of an Azure Speech resource (Keys and Endpoint in the portal).
    """
    if not key or not region:
        raise AssetError(
            "Azure Speech 需要 AZURE_SPEECH_KEY 與 AZURE_SPEECH_REGION（見 .env.example）"
        )
    name = _voice_name(voice)
    import azure.cognitiveservices.speech as speechsdk  # only needed for this engine

    config = speechsdk.SpeechConfig(subscription=key, region=region)
    # The same format as edge-tts, so both engines' clips sound and cache alike.
    config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Audio24Khz48KBitRateMonoMp3
    )

    def speak(text: str, path: Path) -> Speech:
        synthesizer = speechsdk.SpeechSynthesizer(speech_config=config, audio_config=None)
        words: list[Word] = []

        def on_boundary(evt: Any) -> None:
            if evt.boundary_type == speechsdk.SpeechSynthesisBoundaryType.Word:
                start = evt.audio_offset / _TICKS_PER_SECOND
                end = start + evt.duration.total_seconds()
                words.append(Word(evt.text, round(start, 3), round(end, 3)))

        synthesizer.synthesis_word_boundary.connect(on_boundary)
        ssml = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-TW">'
            f'<voice name="{name}"><prosody rate="{rate:+d}%">{xml_escape(text)}</prosody>'
            "</voice></speak>"
        )
        result = synthesizer.speak_ssml_async(ssml).get()
        if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
            details = result.cancellation_details
            reason = getattr(details, "error_details", "") or getattr(details, "reason", "")
            raise AssetError(f"Azure Speech 語音合成失敗：{reason or result.reason}")
        path.write_bytes(result.audio_data)
        return Speech(path, result.audio_duration.total_seconds(), words)

    return _cached_synthesizer(
        "Azure Speech", lambda text: f"azure|{name}|{rate}|{text}", speak, cache_dir
    )


def subtitle_chunks(text: str) -> list[tuple[str, int]]:
    """Narration cut at punctuation into pieces of at most MAX_SUBTITLE_CHARS characters.

    Returns (subtitle text, index in the narration where it starts); a sentence end always
    starts a new subtitle.
    """
    chunks: list[tuple[str, int]] = []
    for m in _PIECE.finditer(text):
        piece = m.group()
        if chunks:
            last, start = chunks[-1]
            if len(last + piece) <= MAX_SUBTITLE_CHARS and not re.search(r"[。！？!?]$", last):
                chunks[-1] = (last + piece, start)
                continue
        chunks.append((piece, m.start()))
    cleaned = [(re.sub(r"[，、。；,.;]+$", "", c).strip(), i) for c, i in chunks]
    return [(c, i) for c, i in cleaned if c]


def time_subtitles(narration: str, seconds: float, words: list[Word]) -> list[dict[str, Any]]:
    """Subtitles with start and end seconds: from the voice's word timings when there are
    any, else spread over the audio by length."""
    chunks = subtitle_chunks(narration)
    if not chunks:
        return []
    if words:
        # Where each spoken word sits in the narration (words the voice reads differently,
        # e.g. expanded numbers, are skipped).
        located: list[tuple[int, Word]] = []
        cursor = 0
        for w in words:
            i = narration.find(w.text, cursor)
            if i >= 0:
                located.append((i, w))
                cursor = i + len(w.text)
        starts = []
        for _, pos in chunks:
            first = next((w for i, w in located if i >= pos), None)
            starts.append(first.start if first else (starts[-1] if starts else 0.0))
    else:
        total = sum(len(c) for c, _ in chunks)
        starts, t = [], 0.0
        for c, _ in chunks:
            starts.append(round(t, 3))
            t += seconds * len(c) / total
    starts[0] = 0.0  # show the first line as the segment opens
    ends = starts[1:] + [seconds]
    return [
        {"text": c, "start": round(s, 3), "end": round(e, 3)}
        for (c, _), s, e in zip(chunks, starts, ends, strict=True)
    ]


def build_assets(
    paper: Paper,
    script: VideoScript,
    out_dir: Path,
    synthesize: Synthesize,
    link: str = "",
    voice: str = "",
) -> dict[str, Any]:
    """Write audio/* and video.json under out_dir; return the manifest."""
    segments: list[dict[str, Any]] = [
        {
            "kind": "hook",
            "narration": script.hook,
            "on_screen_text": script.hook_text,
            "visual": "text",
            "seconds": script.hook_seconds,
        }
    ]
    segments += [
        {"kind": "scene", **scene.model_dump(), "seconds": scene.duration_seconds}
        for scene in script.scenes
    ]
    segments.append(
        {
            "kind": "cta",
            "narration": script.cta,
            "on_screen_text": script.cta,
            "visual": "text",
            "seconds": CTA_SECONDS,
        }
    )

    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    for old in audio_dir.iterdir():
        if old.suffix in {".wav", ".mp3"}:
            old.unlink()
    stems = [audio_dir / f"{i:02d}" for i in range(len(segments))]
    speeches = synthesize([s["narration"] for s in segments], stems)

    for seg, speech in zip(segments, speeches, strict=True):
        if not speech.path.exists() or speech.seconds <= 0:
            raise AssetError(f"語音合成沒有產生 {speech.path.name}")
        seg["audio"] = f"audio/{speech.path.name}"
        seg["audio_seconds"] = round(speech.seconds, 2)
        seg["planned_seconds"] = seg["seconds"]
        # The voice sets the pace: each segment lasts as long as its narration (the script's
        # seconds are only an estimate), never cut off and never left in silence. The clip
        # plays from audio_start, past the voice's leading silence.
        start, end = spoken_span(speech)
        seg["audio_start"] = round(start, 3)
        seg["seconds"] = round(max(MIN_SEGMENT_SECONDS, end - start + PAUSE_SECONDS), 2)
        words = [Word(w.text, w.start - start, w.end - start) for w in speech.words]
        seg["subtitles"] = time_subtitles(seg["narration"], seg["seconds"], words)
        if seg.get("illustration_svg"):
            try:
                seg["illustration_svg"] = sanitize_svg(seg["illustration_svg"])
            except ValueError:
                # An unusable drawing: show the scene's text instead.
                seg["illustration_svg"] = ""
                seg["visual"] = "text"

    manifest = {
        "paper_id": paper.id,
        "arxiv_id": paper.arxiv_id,
        "title": paper.title,
        "source": paper.source,
        "link": link,
        "voice": voice,
        "caption": script.caption,
        "hashtags": script.hashtags,
        "total_seconds": round(sum(s["seconds"] for s in segments), 2),
        "segments": segments,
    }
    (out_dir / "video.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest
