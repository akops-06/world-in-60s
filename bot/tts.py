"""Text-to-speech with Microsoft Edge voices (free, no API key)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import edge_tts

DEFAULT_VOICE = "en-US-AndrewNeural"


async def _speak(text: str, out: Path, voice: str, rate: str) -> None:
    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
    await edge_tts.Communicate(text, voice, rate=rate, proxy=proxy).save(str(out))


def speak(text: str, out: Path, voice: str = DEFAULT_VOICE, rate: str = "+8%") -> float:
    """Write an mp3 to `out` and return its duration in seconds."""
    if os.getenv("TTS_OFFLINE") == "1":  # local layout preview without network
        secs = max(1.5, len(text.split()) / 2.6)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=44100:cl=stereo", "-t", f"{secs:.2f}", str(out)], check=True)
        return audio_duration(out)
    if os.getenv("ELEVENLABS_API_KEY"):
        try:
            _elevenlabs(text, out)
            return audio_duration(out)
        except Exception as e:  # quota finished, outage... -> free voice so the Reel still goes out
            print(f"ElevenLabs failed, falling back to Edge TTS: {e}")
            alert(f"ElevenLabs failed, the free Edge voice was used instead: {e}")
    import time
    for attempt in range(3):
        try:
            asyncio.run(_speak(text, out, voice, rate))
            return audio_duration(out)
        except Exception as e:
            print(f"Edge TTS attempt {attempt + 1} failed: {e}")
            time.sleep(5 * (attempt + 1))
    # Last resort: Google Translate voice, so the Reel still gets made.
    from gtts import gTTS
    alert("Edge TTS failed; used the Google fallback voice. Add/check ELEVENLABS_API_KEY for a better voice.")
    gTTS(text, lang="en", tld="co.uk").save(str(out))
    return audio_duration(out)


def _elevenlabs(text: str, out: Path) -> None:
    """Premium voice. Set ELEVENLABS_API_KEY (+ optional ELEVENLABS_VOICE_ID / ELEVENLABS_MODEL)."""
    import requests

    voice_id = os.getenv("ELEVENLABS_VOICE_ID") or "onwK4e9ZLuTAKqWW03F9"  # "Daniel", British news presenter
    model = os.getenv("ELEVENLABS_MODEL") or "eleven_multilingual_v2"
    resp = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]},
        json={"text": text, "model_id": model},
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(f"ElevenLabs error {resp.status_code}: {resp.text[:300]}")
    out.write_bytes(resp.content)


ALERTS = Path("output/alerts.txt")  # the workflow opens a GitHub issue if this exists


def alert(msg: str) -> None:
    ALERTS.parent.mkdir(parents=True, exist_ok=True)
    with ALERTS.open("a") as f:
        f.write(f"- {msg}\n")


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


def audio_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout.strip())
