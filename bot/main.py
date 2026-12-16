"""One run = one Reel: research -> script -> video -> (optionally) publish.

Usage:
  python -m bot.main                         # research + render, publish if PUBLISH=true
  python -m bot.main --script sample.json    # skip research, render from a saved script

Env:
  REELS_PER_DAY  2 (default) or 1. The workflow runs twice a day; the second
                 run exits early unless REELS_PER_DAY >= 2.
  RUN_SLOT       Set by the workflow: 1 for the first daily run, 2 for the second.
  MODE           "weekly" = a 75-90 s recap of the week's 5-6 biggest stories.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

from .research import ReelScript, build_script
from . import video

HISTORY = Path("data/history.json")  # committed back by the workflow, avoids repeats


def caption_text(script: ReelScript, credits: list[str]) -> str:
    tags = " ".join(f"#{h.lstrip('#')}" for h in script.hashtags)
    photos = ("\n\nVisuals: " + "; ".join(credits)) if credits else ""
    head = (f"{script.title}\n\n{script.caption.strip()}\n\n"
            f"Source: {script.source_name} {script.source_url}")
    ai = "\nVoiceover: AI-generated" if getattr(script, "format", "narrated") != "clip" else ""
    return (head + f"\n\n{tags}" + photos + ai)[:2200]


def load_history() -> list[dict]:
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def save_history(entries: list[dict]) -> None:
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(entries[-60:], indent=2) + "\n")


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", type=Path, help="Render from an existing script JSON")
    ap.add_argument("--out", type=Path, default=Path("output"))
    args = ap.parse_args()

    weekly = (os.getenv("MODE") or "").strip().lower() == "weekly"
    slot = int(os.getenv("RUN_SLOT") or 1)
    per_day = int(os.getenv("REELS_PER_DAY") or 2)
    if not weekly and slot > per_day:
        print(f"Slot {slot} skipped (REELS_PER_DAY={per_day}).")
        return 0

    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y-%m-%d_%H%M")
    args.out.mkdir(parents=True, exist_ok=True)
    history = load_history()

    if args.script:
        script = ReelScript.model_validate_json(args.script.read_text())
    else:
        recent = [f"{h['date']}: [{h['category']}] {h['title']}" for h in history[-14:]
                  if h.get("category") != "WEEKLY"]
        script, notes = build_script(now.date(), recent, weekly)
        if weekly:
            script.category = "WEEKLY"
        (args.out / f"{stamp}-notes.md").write_text(notes)
    (args.out / f"{stamp}-script.json").write_text(script.model_dump_json(indent=2))

    mp4, credits = video.render(
        script, args.out / f"{stamp}.mp4",
        date_text=now.strftime("%d %B %Y"),
        handle=os.getenv("IG_HANDLE") or "@globe60sec",
        voice=os.getenv("TTS_VOICE") or video.tts.DEFAULT_VOICE,
        brand=os.getenv("BRAND") or "GLOBE 60",
    )
    print(f"Video: {mp4} ({video.tts.audio_duration(mp4):.1f}s)")
    caption = caption_text(script, credits)
    (args.out / f"{stamp}-caption.txt").write_text(caption)

    entry = {"date": now.date().isoformat(), "category": script.category,
             "title": script.title, "published": False}
    if os.getenv("PUBLISH", "false").lower() == "true":
        from . import instagram
        ig_id, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
        if instagram.login_kind(token) == "facebook":
            try:
                media_id = instagram.publish_reel(mp4, caption, ig_id, token)
            except Exception as e:  # Meta sometimes refuses direct uploads -> let it fetch a public copy
                print(f"Direct upload failed ({e}); publishing via a public URL instead")
                from .hosting import publish_file
                media_id = instagram.publish_reel_by_url_fb(publish_file(mp4, f"reel-{stamp}"), caption,
                                                            ig_id, token)
        else:
            from .hosting import publish_file
            url = publish_file(mp4, f"reel-{stamp}")
            print(f"Public video URL: {url}")
            media_id = instagram.publish_reel_from_url(url, caption, ig_id, token)
        print(f"Published Reel: {media_id}")
        entry.update(published=True, media_id=media_id)
    else:
        print("PUBLISH is not 'true' - skipped Instagram upload.")
    if not args.script or args.script.parts[0] == "queue":
        save_history(history + [entry])
    video.tts.check_elevenlabs_quota()
    return 0


if __name__ == "__main__":
    sys.exit(main())
