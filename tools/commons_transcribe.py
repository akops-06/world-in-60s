"""Transcribe a Commons video (English) and print timed segments, to find an exact quote. Free.

Usage: python tools/commons_transcribe.py "File:A.webm" [keyword ...]
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.images import UA, commons_search  # noqa: E402

title, keys = sys.argv[1], [k.lower() for k in sys.argv[2:]]
lang = next((k[5:] for k in keys if k.startswith("lang=")), None)   # e.g. 'lang=tr'
keys = [k for k in keys if not k.startswith("lang=")]
if title.startswith("URL:") and title.endswith((".mp3", ".m4a")):   # an audio file, e.g. a released 911 call
    subprocess.run(["curl", "-fsSL", "-A", UA["User-Agent"], "-o", "/tmp/web.audio", title[4:]], check=True)
    ua, src = [], "/tmp/web.audio"
elif title.startswith("URL:"):   # a public post (yt-dlp); transcribed in its own language
    subprocess.run(["yt-dlp", "-q", "--extractor-args", "twitter:api=syndication", "-f", "b/bv*+ba", "--merge-output-format", "mp4", "-o", "/tmp/web.mp4",
                    title[4:]], check=True)
    ua, src = [], "/tmp/web.mp4"
else:
    pages = commons_search({"action": "query", "format": "json", "titles": title, "prop": "videoinfo",
                            "viprop": "url"})
    ua, src = ["-user_agent", UA["User-Agent"]], pages[0]["videoinfo"][0]["url"]
subprocess.run(["ffmpeg", "-loglevel", "error", *ua, "-i", src, "-vn", "-ac", "1",
                "-ar", "16000", "/tmp/a.wav"], check=True)
from faster_whisper import WhisperModel  # noqa: E402
web = title.startswith("URL:")
model = WhisperModel("medium" if web else "small.en", device="cpu", compute_type="int8")
import wave  # noqa: E402
import numpy as np  # noqa: E402
with wave.open("/tmp/a.wav") as w:
    audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
segs, _ = model.transcribe(audio, language=lang or (None if web else "en"), vad_filter=False,
                          word_timestamps=web)
for s in segs:
    hit = any(k in s.text.lower() for k in keys)
    print(f"{'>>' if hit else '  '} {s.start:7.1f}-{s.end:7.1f} {s.text.strip()}", flush=True)
    for w in (s.words or []) if web else []:
        print(f"      {w.start:6.2f}-{w.end:6.2f} {w.word}", flush=True)
