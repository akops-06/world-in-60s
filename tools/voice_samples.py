"""Make short ElevenLabs samples of several news-style voices (mp3) for choosing one."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.tts import _elevenlabs  # noqa: E402

TEXT = ("Twenty of the world's most powerful leaders are meeting at a golf resort owned by the host. "
        "China's Xi Jinping is attending. Vladimir Putin is not. And one member wasn't even invited.")

VOICES = {
    "1-Brian": "nPczCjzI2devNBz1zQrb",
    "2-Daniel": "onwK4e9ZLuTAKqWW03F9",
    "3-George": "JBFqnCBsd6RMkjVDRZzb",
    "4-Eric": "cjVigY5qzO86Huf0OWal",
    "5-Alice": "Xb7hH8MSUJpSbSDYk0k2",
}

out = Path(sys.argv[1] if len(sys.argv) > 1 else "voices")
out.mkdir(exist_ok=True)
for name, vid in VOICES.items():
    try:
        _elevenlabs(TEXT, out / f"{name}.mp3", voice_id=vid)
        print("ok", name)
    except Exception as e:
        print("failed", name, e)
