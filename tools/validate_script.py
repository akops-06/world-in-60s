"""Check a Reel script JSON before it goes into queue/. Usage: python tools/validate_script.py FILE"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.research import ReelScript  # noqa: E402

s = ReelScript.model_validate_json(Path(sys.argv[1]).read_text())
if s.format == "clip":
    if not s.soundbite:
        sys.exit("clip format needs soundbite.speaker and soundbite.video_query")
    print(f"OK (clip): {s.title!r}, speaker {s.soundbite.speaker}")
    sys.exit(0)
words = len(" ".join([s.hook, *(b.narration for b in s.beats), s.outro]).split())
weekly = s.category.upper() == "WEEKLY"
lo, hi = (190, 220) if weekly else (130, 145)
print(f"OK: {s.title!r}, {len(s.beats)} beats, {words} spoken words (target {lo}-{hi})")
if not lo - 10 <= words <= hi + 5:
    sys.exit(f"Word count {words} is outside {lo}-{hi}: shorten or lengthen the narration.")
