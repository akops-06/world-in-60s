"""Speak a promo script (promo/*.json) once and save the voice + word timings, so the video can be
re-cut without spending voice credits again. Usage: python tools/tts_promo.py promo/x.json OUT_DIR"""
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import tts  # noqa: E402

spec = json.loads(Path(sys.argv[1]).read_text())
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
tts.SAY_AS.update(spec.get("say_as", {}))
text = " ".join(s["text"] for s in spec["segments"])
s = tts.speak(text, out / "voice.mp3")
(out / "words.json").write_text(json.dumps(
    {"duration": s.duration, "words": [asdict(w) for w in s.words]}, ensure_ascii=False, indent=1))
print(f"{s.duration:.1f}s, {len(text)} characters")
tts.check_elevenlabs_quota()
if tts.ALERTS.exists():
    print(tts.ALERTS.read_text())
