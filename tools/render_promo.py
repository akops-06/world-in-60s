"""Render a promo Reel for the account's own app, in the Globe 60 look, from ready clips.

Differs from a news Reel on purpose: a permanent PROMO tag, a "GAME PROMO" kicker, an app end card,
and a brand strip above the clip so the game's own top bar stays readable. Never publishes anything.

Usage: python tools/render_promo.py promo/x.json KIT_DIR VOICE_DIR OUT.mp4
  KIT_DIR    folder with the clips and images named in the script
  VOICE_DIR  voice.mp3 + words.json from tools/tts_promo.py
"""
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import tts, video as v  # noqa: E402

STRIP = 190                 # brand strip above the clip
CLIP_H = 1210               # 1240 px clips lose only 30 px of their bottom tab bar
v.MEDIA_H = v.BAND_Y = STRIP + CLIP_H   # moves the caption band, labels and wipe below the clip
GAME_VOLUME = 0.6          # game sounds under the voice


def base_overlay(tag: str, label: str = "") -> Image.Image:
    o = Image.new("RGBA", (v.W, v.H), (0, 0, 0, 0))
    o.alpha_composite(v._brand_zone().crop((0, 60, v.W, 60 + STRIP)), (0, 0))
    o.alpha_composite(v._brand_zone(), (0, v.BAND_Y + v.BAND_H))
    d = ImageDraw.Draw(o)
    d.rectangle((0, v.BAND_Y, v.W, v.BAND_Y + v.BAND_H), fill=v.RED + (255,))
    d.rectangle((0, v.BAND_Y, v.W, v.BAND_Y + 5), fill=(255, 255, 255, 70))
    o.alpha_composite(v._logo(84), (54, 88))
    d.text((158, 98), "GLOBE 60", font=v._anton(46), fill=v.WHITE)
    f = v._oswald(32, "SemiBold")
    tw = d.textlength(tag, font=f)
    d.rounded_rectangle((v.W - 54 - tw - 36, 100, v.W - 54, 160), radius=8, fill=v.YELLOW)
    d.text((v.W - 54 - tw - 18, 106), tag, font=f, fill=v.NAVY)
    if label:
        v._label(d, 54, v.MEDIA_H - 100, label.upper())
    return o


def headline(o: Image.Image, text: str, kicker: str, reveal: float) -> None:
    """Opening headline over the street scene, clear of the game's banner at the bottom."""
    d = ImageDraw.Draw(o)
    f = v._anton(112)
    lines = v._wrap(d, text.upper(), f, v.W - 120)
    y = STRIP + 250
    kf = v._oswald(38, "SemiBold")
    tw = d.textlength(kicker, font=kf)
    d.rectangle((40, y - 74, 40 + tw + 40, y - 8), fill=v.YELLOW)
    d.text((60, y - 72), kicker, font=kf, fill=v.NAVY)
    d.rectangle((40, y - 8, 80 + max(d.textlength(x, font=f) for x in lines), y + len(lines) * 128 + 8),
                fill=(8, 12, 22, 235))
    shown = round(sum(map(len, lines)) * reveal)
    for line in lines:
        d.text((60, y - 22), line[:max(0, shown)], font=f, fill=v.WHITE)
        shown -= len(line)
        y += 128


def end_card(icon: Path, name: str, lines: list[str], tag: str) -> Image.Image:
    o = base_overlay(tag)
    z = v._brand_zone()
    for y in range(STRIP, v.BAND_Y, z.height):
        o.alpha_composite(z.crop((0, 0, v.W, min(z.height, v.BAND_Y - y))), (0, y))
    size = 460
    im = Image.open(icon).convert("RGBA").resize((size, size), Image.LANCZOS)
    m = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=412, fill=255)
    im.putalpha(m.resize((size, size), Image.LANCZOS))
    o.alpha_composite(im, ((v.W - size) // 2, 330))
    d = ImageDraw.Draw(o)
    for text, y, f, col in [(name, 850, v._anton(130), v.WHITE), (lines[0], 1040, v._anton(72), v.YELLOW),
                            (lines[1], 1170, v._oswald(42, "Medium"), v.MUTED)]:
        d.text(((v.W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=col)
    return o


def main() -> None:
    script, kit, voice_dir, out = (Path(a).resolve() for a in sys.argv[1:5])
    spec = json.loads(script.read_text())
    segs = spec["segments"]
    voice = voice_dir / "voice.mp3"
    data = json.loads((voice_dir / "words.json").read_text())
    speech = tts.Speech(voice, data["duration"] + 0.9, [tts.Word(**w) for w in data["words"]])
    parts = v._split_part([s["text"] for s in segs], speech)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        sounds, jobs = [], []
        for i, (s, (a, b, words)) in enumerate(zip(segs, parts)):
            a, b = round(a * v.FPS) / v.FPS, round(b * v.FPS) / v.FPS
            dur = b - a
            anim, anim_dur = None, 0.0
            if "end_card" in s:
                ov = end_card(kit / s["end_card"], spec["app_name"], spec["end_lines"], spec["tag"])
            else:
                ov = base_overlay(spec["tag"], s.get("label", ""))
            if i == 0:
                plain = ov.copy()

                def anim(t, plain=plain):
                    fr = plain.copy()
                    if t < 4.0:     # then the game is shown on its own
                        headline(fr, spec["title"], spec["kicker"], min(1.0, t / 0.9))
                    return fr
                anim_dur = 4.0
            seg = v.Segment(ov, v.Shot(), words=words, anim=anim, anim_dur=anim_dur)
            track = v._overlay_track(seg, dur, work, i)
            speed = s.get("speed", 1)      # below 1 = slow motion
            if "clip" in s:
                src = ["-ss", str(s["start"]), "-i", str(kit / s["clip"])]
                left = (tts.audio_duration(kit / s["clip"]) - s["start"]) / speed
                print(f"{i}: {dur:.1f}s of {s['clip']} (from {s['start']}s, {left:.1f}s left)")
                sounds.append((a, min(dur, left), kit / s["clip"], s["start"], speed))
            else:
                src = ["-loop", "1", "-framerate", str(v.FPS), "-i", str(kit / (s.get("image") or s["end_card"]))]
                print(f"{i}: {dur:.1f}s still")
            # stills get a slow 3% push-in, done at double size so it moves smoothly
            zoom = (f"scale=w='trunc({2 * v.W}*(1+0.03*t/{dur:.3f})/2)*2':h=-2:eval=frame,"
                    f"crop={2 * v.W}:2480:(iw-ow)/2:0," if "image" in s else "")
            graph = (f"[0:v]{zoom}setpts=PTS/{speed},scale={v.W}:1240:force_original_aspect_ratio=increase,crop={v.W}:{CLIP_H}:0:0,"
                     f"setsar=1,fps={v.FPS},tpad=stop_mode=clone:stop_duration=20,"
                     f"pad={v.W}:{v.H}:0:{STRIP}:black[bg];"
                     f"[1:v]fps={v.FPS},format=rgba[ov];[bg][ov]overlay=0:0[v]")
            f = work / f"seg{i}.mp4"
            jobs.append(["ffmpeg", "-y", "-loglevel", "error", *src, "-f", "concat", "-safe", "0", "-i",
                            track.name, "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-preset",
                            "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-frames:v",
                            str(round(dur * v.FPS)), f.name])
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda cmd: subprocess.run(cmd, check=True, cwd=work), jobs))
        (work / "parts.txt").write_text("".join(f"file '{cmd[-1]}'\n" for cmd in jobs))
        total = round(parts[-1][1] * v.FPS) / v.FPS
        args, chains = [], []
        for k, (a, d, src, start, speed) in enumerate(sounds):
            args += ["-ss", str(start), "-t", f"{d * speed:.3f}", "-i", str(src)]
            chains.append(f"[{k + 2}:a]aresample=44100,aformat=channel_layouts=stereo,volume={GAME_VOLUME},atempo={speed},"
                          f"afade=t=in:d=0.1,afade=t=out:st={max(d - 0.2, 0):.2f}:d=0.2,"
                          f"adelay={round(a * 1000)}:all=1[s{k}]")
        graph = ";".join(["[1:a]aresample=44100,aformat=channel_layouts=stereo,apad[voice]", *chains]) + \
            ";[voice]" + "".join(f"[s{k}]" for k in range(len(sounds))) + \
            f"amix=inputs={len(sounds) + 1}:normalize=0:duration=first,alimiter=limit=0.89:level=0[a]"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "parts.txt",
                        "-i", str(voice), *args, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}",
                        "-movflags", "+faststart", str(out)], check=True, cwd=work)
    print(f"{out} ({total:.1f}s)")


if __name__ == "__main__":
    main()
