"""Voice-over with word timings.

The narration is spoken in as few requests as possible (natural, continuous
delivery), and we get the start/end time of every word back so that segments
and word-by-word captions line up exactly.

Engines, in order: ElevenLabs (ELEVENLABS_API_KEY) -> Edge TTS (free) ->
Google TTS (last resort, timings estimated).
"""

from __future__ import annotations

import asyncio
import base64
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_VOICE = "en-US-AndrewNeural"              # Edge fallback voice
DEFAULT_ELEVEN_VOICE = "QngvLQR8bsLR5bzoa6Vv"      # "Michael Dan - British Documentary Narrator" (Voice Library)
ALERTS = Path("output/alerts.txt")  # the workflow opens a GitHub issue if this exists


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Speech:
    path: Path
    duration: float
    words: list[Word]


def alert(msg: str) -> None:
    ALERTS.parent.mkdir(parents=True, exist_ok=True)
    with ALERTS.open("a") as f:
        f.write(f"- {msg}\n")


def audio_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout.strip())


def _estimate_words(text: str, duration: float) -> list[Word]:
    tokens = text.split()
    total = sum(len(t) + 1 for t in tokens) or 1
    t, out = 0.0, []
    for tok in tokens:
        d = duration * (len(tok) + 1) / total
        out.append(Word(t, t + d, tok))
        t += d
    return out


# ---------- ElevenLabs ----------

def _elevenlabs(text: str, out: Path, voice_id: str | None = None, model: str | None = None) -> list[Word]:
    import requests

    voice_id = voice_id or os.getenv("ELEVENLABS_VOICE_ID") or DEFAULT_ELEVEN_VOICE
    model = model or os.getenv("ELEVENLABS_MODEL") or "eleven_multilingual_v2"
    key = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
    # Use the voice's own recommended settings (what its creator tuned it for); only adjust speed.
    settings = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True}
    try:
        r = requests.get(f"https://api.elevenlabs.io/v1/voices/{voice_id}/settings", headers=key, timeout=30)
        if r.ok:
            settings.update({k: v for k, v in r.json().items() if v is not None})
    except requests.RequestException:
        pass
    # Newsreader delivery: steady tone (no emotional swings between sentences), natural pace.
    settings["stability"] = float(os.getenv("ELEVENLABS_STABILITY") or 0.65)
    settings["style"] = float(os.getenv("ELEVENLABS_STYLE") or 0.0)
    settings["speed"] = float(os.getenv("ELEVENLABS_SPEED") or 1.15)
    print(f"ElevenLabs voice {voice_id} settings: {settings}")
    resp = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps",
        params={"output_format": "mp3_44100_128"},
        headers=key,
        json={"text": text, "model_id": model, "voice_settings": settings},
        timeout=180,
    )
    if not resp.ok:
        raise RuntimeError(f"ElevenLabs error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    words, cur, s0, e0 = [], "", None, 0.0
    for ch, s, e in zip(al.get("characters") or [], al.get("character_start_times_seconds") or [],
                        al.get("character_end_times_seconds") or []):
        if ch.isspace():
            if cur:
                words.append(Word(s0, e0, cur))
            cur, s0 = "", None
            continue
        if s0 is None:
            s0 = s
        cur += ch
        e0 = e
    if cur:
        words.append(Word(s0, e0, cur))
    return words


# ---------- Edge ----------

async def _edge(text: str, out: Path, voice: str, rate: str) -> list[Word]:
    import edge_tts

    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
    comm = edge_tts.Communicate(text, voice, rate=rate, proxy=proxy, boundary="WordBoundary")
    words = []
    with out.open("wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append(Word(s, s + chunk["duration"] / 1e7, chunk["text"]))
    return words


def _clean_voice(path: Path) -> None:
    """Remove low rumble / steady hiss from the voice (some library voices carry room noise)
    and bring it to a standard loudness. Keeps the exact timing."""
    tmp = path.with_suffix(".clean.mp3")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-af",
                        "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=11",
                        "-ar", "44100", "-b:a", "192k", str(tmp)])
    if r.returncode == 0:
        tmp.replace(path)


SAY_AS = {"Türkiye": "Tur-kee-yay"}   # real spelling -> what the voice should read


def speak(text: str, out: Path, voice: str = DEFAULT_VOICE, rate: str = "+8%") -> Speech:
    """Speak `text` into `out` (mp3) and return its duration and word timings."""
    if os.getenv("TTS_OFFLINE") == "1":  # local layout preview without network
        secs = max(1.5, len(text.split()) / 2.6)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=44100:cl=stereo", "-t", f"{secs:.2f}", str(out)], check=True)
        return Speech(out, audio_duration(out), _estimate_words(text, secs))

    if os.getenv("ELEVENLABS_API_KEY"):
        try:
            # The voice misreads some names; it hears a phonetic spelling, the subtitles keep the real one.
            spoken = text
            for real, say in SAY_AS.items():
                spoken = spoken.replace(real, say)
            words = _elevenlabs(spoken, out)
            for w in words:
                for real, say in SAY_AS.items():
                    w.text = w.text.replace(say, real)
            _clean_voice(out)
            dur = audio_duration(out)
            return Speech(out, dur, words or _estimate_words(text, dur))
        except Exception as e:  # quota finished, outage... -> free voice so the Reel still goes out
            print(f"ElevenLabs failed, falling back to Edge TTS: {e}")
            alert(f"ElevenLabs failed, the free Edge voice was used instead: {e}")

    for attempt in range(3):
        try:
            words = asyncio.run(_edge(text, out, voice, rate))
            dur = audio_duration(out)
            return Speech(out, dur, words or _estimate_words(text, dur))
        except Exception as e:
            print(f"Edge TTS attempt {attempt + 1} failed: {e}")
            time.sleep(5 * (attempt + 1))

    from gtts import gTTS
    alert("ElevenLabs and Edge TTS failed; used the Google fallback voice.")
    gTTS(text, lang="en", tld="co.uk").save(str(out))
    dur = audio_duration(out)
    return Speech(out, dur, _estimate_words(text, dur))


def check_elevenlabs_quota(chars_per_reel: int = 1000, warn_reels: int = 5) -> None:
    """Warn (via alert) when fewer than `warn_reels` Reels' worth of characters remain."""
    key = os.getenv("ELEVENLABS_API_KEY")
    if not key:
        return
    import requests

    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription",
                         headers={"xi-api-key": key}, timeout=30)
        r.raise_for_status()
        sub = r.json()
    except Exception as e:
        alert(f"Could not read ElevenLabs quota: {e}")
        return
    left = sub.get("character_limit", 0) - sub.get("character_count", 0)
    print(f"ElevenLabs characters left: {left}")
    if left < chars_per_reel * warn_reels:
        alert(f"ElevenLabs quota is low: {left} characters left "
              f"(about {max(left, 0) // chars_per_reel} Reels). Upgrade the plan or wait for the monthly reset.")
