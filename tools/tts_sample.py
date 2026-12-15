"""Speak one short line through the bot's own TTS path (same settings + cleanup). ~200 credits."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.tts import speak  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
text = ("Leaders of the world's biggest economies are meeting in Miami. "
        "Here is what has happened at the G20 so far.")
s = speak(text, out / "sample.mp3")
print(f"{s.duration:.1f}s, {len(text)} characters")
