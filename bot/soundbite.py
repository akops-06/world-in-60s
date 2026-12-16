"""Turn a speech clip (any language) into a short soundbite with English subtitles.

Uses faster-whisper locally (no API key): it detects the spoken language and
translates straight to English with timestamps.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .footage import Clip


@dataclass
class Soundbite:
    start: float
    end: float
    language: str
    lines: list[tuple[float, float, str]]  # (start, end, english text), relative to `start`


_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(os.getenv("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
    return _MODEL


def extract(clip: Clip, work: Path, min_len: float = 7, max_len: float = 14,
            scan: float = 90) -> Soundbite | None:
    """Find the first stretch of continuous speech of `min_len`-`max_len` seconds."""
    wav = work / f"{clip.path.stem}_speech.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip.path), "-t", str(scan),
                    "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True)
    import numpy as np
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "s16le", "-ac", "1",
                          "-ar", "16000", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
    # English speech: plain transcription (exact words); other languages: translate to English.
    segments, info = _model().transcribe(audio, task="transcribe", vad_filter=True, beam_size=5)
    segments = list(segments)
    if info.language == "en":  # the English-only model gets the exact words noticeably more often
        from faster_whisper import WhisperModel
        en = WhisperModel("small.en", device="cpu", compute_type="int8")
        segments, _ = en.transcribe(audio, language="en", vad_filter=True, beam_size=5)
        segments = list(segments)
    else:
        segments, info = _model().transcribe(audio, task="translate", vad_filter=True, beam_size=5)
    segs = [(s.start, s.end, s.text.strip()) for s in segments if s.text.strip()]
    if not segs:
        return None

    # Grow a window of consecutive segments (gap < 1.5s) until it reaches min_len.
    for i in range(len(segs)):
        chosen = [segs[i]]
        for s in segs[i + 1:]:
            if s[0] - chosen[-1][1] > 1.5 or s[1] - chosen[0][0] > max_len:
                break
            chosen.append(s)
        length = chosen[-1][1] - chosen[0][0]
        if length >= min_len:
            t0 = max(0.0, chosen[0][0] - 0.2)
            t1 = chosen[-1][1] + 0.3
            lines = [(a - t0, b - t0, txt) for a, b, txt in chosen]
            return Soundbite(t0, t1, info.language, lines)
    return None
