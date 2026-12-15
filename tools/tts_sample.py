"""Speak one short line through the bot's own TTS path (same settings + cleanup). ~200 credits."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.tts import speak  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
text = ("Leaders of the world's biggest economies are meeting in Miami. "
        "Here is what has happened at the G20 so far.")
import os  # noqa: E402
for model in (os.getenv("MODELS") or "eleven_multilingual_v2").split(","):
    os.environ["ELEVENLABS_MODEL"] = model.strip()
    try:
        s = speak(text, out / f"sample-{model.strip()}.mp3")
        print(f"{model}: {s.duration:.1f}s, {len(text)} characters")
    except Exception as e:
        print(f"{model}: failed {e}")
