"""Render a 1080x1920 news Reel from real footage and photos.

Each segment's background is, in order of preference: a real video clip
(muted, under the voice-over), or a real photo with a slow zoom (Ken Burns).
A "soundbite" segment plays a speech clip with its ORIGINAL audio and
English subtitles. Text overlays, progress bar and subtitles go on top."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import footage, images, tts
from .footage import Clip

W, H = 1080, 1920
FPS = 30
PAD = 0.25    # silence after each segment, seconds
ZOOM = 0.10   # how far each background zooms over its segment

BG_TOP, BG_BOTTOM = (22, 40, 78), (6, 12, 28)   # logo navy
ACCENT = (214, 32, 39)                             # logo red
WHITE = (255, 255, 255)
MUTED = (200, 206, 220)

# Inter Display (same font as the logo), DejaVu as fallback.
FONTS = {
    True: ["/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    False: ["/usr/share/fonts/opentype/inter/InterDisplay-Medium.otf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
}


def _font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    for p in FONTS[bold]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=font) <= max_w:
            line = test
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


# ---------- backgrounds ----------

def _gradient_bg() -> Image.Image:
    grad = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        grad.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)))
    return grad.resize((W, H))


def _shade() -> Image.Image:
    """Darkening mask: strong at top and bottom so text stays readable on photos."""
    col = Image.new("L", (1, H))
    for y in range(H):
        t = y / (H - 1)
        top = max(0.0, 1 - t / 0.45)
        bottom = max(0.0, (t - 0.45) / 0.55)
        col.putpixel((0, y), int(255 * (0.30 + 0.60 * max(top, bottom))))
    return col.resize((W, H))


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / img.width, h / img.height)
    r = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), Image.LANCZOS)
    x, y = (r.width - w) // 2, (r.height - h) // 2
    return r.crop((x, y, x + w, y + h))


def photo_bg(photo: Image.Image) -> Image.Image:
    """Fit any photo into 9:16: blurred copy fills the frame, sharp photo in the middle."""
    fill = _cover(photo, W // 4, H // 4).filter(ImageFilter.GaussianBlur(10)).resize((W, H))
    if photo.width >= photo.height:          # landscape: full width, centered
        sharp = _cover(photo, W, min(H, round(photo.height * W / photo.width)))
    else:                                    # portrait: fill the whole frame
        sharp = _cover(photo, W, H)
    fill.paste(sharp, ((W - sharp.width) // 2, (H - sharp.height) // 2))
    return Image.composite(Image.new("RGB", (W, H), (5, 8, 18)), fill, _shade())


# ---------- overlays (transparent) ----------

def _overlay(brand: str, date_text: str, step: int, total: int) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    gap, x0, x1, y = 12, 70, W - 70, 100
    seg_w = (x1 - x0 - gap * (total - 1)) / total
    for k in range(total):
        sx = x0 + k * (seg_w + gap)
        d.rounded_rectangle((sx, y, sx + seg_w, y + 10), radius=5,
                            fill=ACCENT if k <= step else (255, 255, 255, 90))
    f = _font(True, 44)
    tw = d.textlength(brand, font=f)
    d.rounded_rectangle((70, 150, 70 + tw + 60, 230), radius=16, fill=ACCENT)
    d.text((100, 163), brand, font=f, fill=WHITE)
    d.text((70, 260), date_text, font=_font(False, 40), fill=MUTED,
           stroke_width=2, stroke_fill=(0, 0, 0))
    return img


def _text(d, text, font, y, fill, max_w=W - 140, spacing=14, x=70) -> int:
    for line in _wrap(d, text, font, max_w):
        d.text((x, y), line, font=font, fill=fill, stroke_width=3, stroke_fill=(0, 0, 0))
        y += font.size + spacing
    return y


def _subtitle(img: Image.Image, text: str) -> None:
    d = ImageDraw.Draw(img)
    f = _font(True, 56)
    lines = _wrap(d, text, f, W - 200)
    line_h = f.size + 16
    box_h = line_h * len(lines) + 50
    top = H - 420 - box_h
    d.rounded_rectangle((60, top, W - 60, top + box_h), radius=24, fill=(0, 0, 0, 185))
    y = top + 25
    for line in lines:
        tw = d.textlength(line, font=f)
        d.text(((W - tw) / 2, y), line, font=f, fill=WHITE)
        y += line_h


def _chunks(text: str, max_words: int = 8) -> list[str]:
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        words = sentence.split()
        for i in range(0, len(words), max_words):
            out.append(" ".join(words[i:i + max_words]))
    return [c for c in out if c]


@dataclass
class Segment:
    overlay: Image.Image
    narration: str = ""                 # voice-over text (empty for soundbites)
    background: Image.Image | None = None
    clip: Clip | None = None            # real footage behind the voice-over
    soundbite: object | None = None     # soundbite.Soundbite: clip plays with its own audio
    label: str = ""                     # e.g. "GIORGIA MELONI · ITALIAN → ENGLISH"


def _title_overlay(o: Image.Image, category: str, title: str) -> None:
    d = ImageDraw.Draw(o)
    d.text((70, 360), category.upper(), font=_font(True, 50), fill=ACCENT,
           stroke_width=3, stroke_fill=(0, 0, 0))
    _text(d, title.upper(), _font(True, 92), 430, WHITE)


def _beat_overlay(o: Image.Image, on_screen: str, source: str) -> None:
    d = ImageDraw.Draw(o)
    end = _text(d, on_screen.upper(), _font(True, 84), 360, WHITE, max_w=W - 200, x=110)
    d.rectangle((70, 365, 82, end - 14), fill=ACCENT)
    d.text((70, H - 330), f"Source: {source}", font=_font(False, 36), fill=MUTED,
           stroke_width=2, stroke_fill=(0, 0, 0))


def _outro_overlay(o: Image.Image, handle: str) -> None:
    d = ImageDraw.Draw(o)
    y = _text(d, "FOLLOW", _font(True, 130), 640, WHITE)
    y = _text(d, "FOR THE WORLD", _font(True, 90), y, ACCENT)
    y = _text(d, "IN 60 SECONDS", _font(True, 90), y, ACCENT)
    if handle:
        _text(d, handle, _font(False, 56), y + 40, MUTED)


# ---------- rendering ----------

_SHADE_PNG: Path | None = None


def _shade_png(work: Path) -> Path:
    """Transparent dark gradient laid over video clips so text stays readable."""
    global _SHADE_PNG
    p = work / "shade.png"
    if not p.exists():
        mask = _shade()
        img = Image.new("RGBA", (W, H), (5, 8, 18, 0))
        img.putalpha(mask)
        img.save(p)
    return p


def _overlay_track(seg: Segment, dur: float, work: Path, idx: int) -> Path:
    """Write a concat list of overlay PNGs (text + timed subtitles)."""
    entries: list[tuple[Image.Image, float]] = []
    if seg.soundbite is not None:
        base = seg.overlay
        t = 0.0
        for a, b, text in seg.soundbite.lines:
            if a > t + 0.05:
                entries.append((base, a - t))
            frame = base.copy()
            _subtitle(frame, text)
            entries.append((frame, b - max(a, t)))
            t = b
        if dur > t:
            entries.append((base, dur - t))
    else:
        chunks = _chunks(seg.narration) or [""]
        total_chars = sum(len(c) for c in chunks) or 1
        for j, chunk in enumerate(chunks):
            frame = seg.overlay.copy()
            if chunk:
                _subtitle(frame, chunk)
            share = (dur - PAD) * len(chunk) / total_chars + (PAD if j == len(chunks) - 1 else 0)
            entries.append((frame, share))

    lines = []
    for j, (img, d) in enumerate(entries):
        fp = work / f"ov{idx}_{j}.png"
        img.save(fp)
        lines += [f"file '{fp.name}'", f"duration {max(d, 0.04):.3f}"]
    lines.append(f"file '{fp.name}'")
    lst = work / f"ov{idx}.txt"
    lst.write_text("\n".join(lines) + "\n")
    return lst


def _clip_video_filter(src: str) -> str:
    """9:16 from any clip: blurred cover fill + sharp centered video."""
    return (f"{src}split[a][b];"
            f"[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
            f"boxblur=10:2,scale={W}:{H}[fill];"
            f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
            f"[fill][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={FPS}")


def _render_segment(seg: Segment, work: Path, idx: int, voice: str) -> Path:
    out = work / f"seg{idx}.mp4"
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]

    if seg.soundbite is not None:
        sb = seg.soundbite
        dur = sb.end - sb.start
        ov = _overlay_track(seg, dur, work, idx)
        graph = (_clip_video_filter("[0:v]") + "[v0];"
                 "[v0][1:v]overlay=0:0[v1];"
                 f"[2:v]fps={FPS},format=rgba[ov];[v1][ov]overlay=0:0,"
                 "fade=t=in:st=0:d=0.25[v];"
                 "[0:a]loudnorm=I=-16:TP=-1.5,afade=t=in:d=0.2,"
                 f"afade=t=out:st={max(dur - 0.3, 0):.2f}:d=0.3[a]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-ss", f"{sb.start:.2f}", "-t", f"{dur:.2f}", "-i", str(seg.clip.path),
                        "-i", _shade_png(work).name,
                        "-f", "concat", "-safe", "0", "-i", ov.name,
                        "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *enc,
                        "-t", f"{dur:.2f}", out.name], check=True, cwd=work)
        return out

    audio = work / f"seg{idx}.mp3"
    dur = tts.speak(seg.narration, audio, voice=voice) + PAD
    ov = _overlay_track(seg, dur, work, idx)

    if seg.clip is not None:
        start = seg.clip.duration * 0.15 if seg.clip.duration > dur * 1.5 else 0
        graph = (_clip_video_filter("[0:v]") + "[v0];"
                 "[v0][1:v]overlay=0:0[v1];"
                 f"[2:v]fps={FPS},format=rgba[ov];[v1][ov]overlay=0:0,fade=t=in:st=0:d=0.25[v]")
        inputs = ["-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", str(seg.clip.path),
                  "-i", _shade_png(work).name]
    else:
        frames = int(dur * FPS) + 1
        bg = work / f"bg{idx}.jpg"
        (seg.background or _gradient_bg()).resize((W * 2, H * 2), Image.LANCZOS).save(bg, quality=92)
        z = f"1+{ZOOM}*on/{frames}" if idx % 2 == 0 else f"{1 + ZOOM}-{ZOOM}*on/{frames}"
        graph = (f"[0:v]zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                 f":d={frames}:s={W}x{H}:fps={FPS}[v0];"
                 "[v0]null[v1];"
                 f"[2:v]fps={FPS},format=rgba[ov];[v1][ov]overlay=0:0,fade=t=in:st=0:d=0.25[v]")
        inputs = ["-i", bg.name, "-f", "lavfi", "-i", "nullsrc=s=16x16:d=1"]

    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs,
                    "-f", "concat", "-safe", "0", "-i", ov.name,
                    "-i", audio.name,
                    "-filter_complex", graph, "-map", "[v]", "-map", "3:a", *enc,
                    "-af", f"apad=pad_dur={PAD}", "-t", f"{dur:.3f}", out.name],
                   check=True, cwd=work)
    return out


def _speaker_overlay(o: Image.Image, label: str, context: str = "") -> None:
    d = ImageDraw.Draw(o)
    f = _font(True, 40)
    tw = d.textlength(label, font=f)
    d.rounded_rectangle((70, 360, 70 + tw + 50, 430), radius=14, fill=(0, 0, 0, 190))
    d.text((95, 372), label, font=f, fill=WHITE)
    if context:  # say where the clip is from, so it is never mistaken for today's remarks
        fc = _font(False, 34)
        lines = _wrap(d, "ARCHIVE: " + context, fc, W - 190)[:2]
        y = 450
        for line in lines:
            d.text((72, y), line, font=fc, fill=MUTED, stroke_width=2, stroke_fill=(0, 0, 0))
            y += 46


def _archive_tag(o: Image.Image) -> None:
    d = ImageDraw.Draw(o)
    f = _font(True, 30)
    text = "ARCHIVE FOOTAGE"
    tw = d.textlength(text, font=f)
    d.rounded_rectangle((W - 70 - tw - 36, 160, W - 70, 220), radius=10, fill=(0, 0, 0, 170))
    d.text((W - 70 - tw - 18, 172), text, font=f, fill=MUTED)


def render(script, out_path: Path, date_text: str, handle: str = "",
           voice: str = tts.DEFAULT_VOICE, brand: str = "GLOBE 60",
           backgrounds: dict[int, Image.Image] | None = None) -> tuple[Path, list[str]]:
    """Returns (video path, footage/photo credits).
    `backgrounds` skips all footage/photo search (offline layout tests)."""
    credits: list[str] = []
    space = script.category.upper() in ("SPACE", "SCIENCE")
    offline = backgrounds is not None

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        def clip_for(query: str) -> Clip | None:
            if offline or not query:
                return None
            c = footage.find_clip(query, work, space=space)
            if c:
                credits.append(c.credit)
            return c

        def photo_for(i: int, query: str) -> Image.Image | None:
            if offline:
                return backgrounds.get(i)
            p = images.find_photo(query, space=space) if query else None
            if p:
                credits.append(p.credit)
                return photo_bg(p.image)
            return None

        def visual(i: int, video_q: str, image_q: str) -> tuple[Clip | None, Image.Image | None]:
            c = clip_for(video_q)
            return (c, None) if c else (None, photo_for(i, image_q))

        sb_seg = None
        sb = getattr(script, "soundbite", None)
        if sb and not offline:
            c = footage.find_clip(sb.video_query, work, min_secs=8)
            if c and sb.speaker.split()[-1].lower() not in (c.title + c.credit).lower():
                print(f"Soundbite clip {c.title!r} does not name {sb.speaker}; skipped")
                c = None
            if c:
                from . import soundbite
                try:
                    bite = soundbite.extract(c, work)
                except Exception as e:
                    print(f"Soundbite failed: {e}")
                    bite = None
                if bite:
                    credits.append(c.credit)
                    tag = "ORIGINAL AUDIO" if bite.language == "en" else \
                        f"{bite.language.upper()} → ENGLISH SUBTITLES"
                    sb_seg = (c, bite, f"{sb.speaker.upper()} · {tag}")

        total = len(script.beats) + 2 + (1 if sb_seg else 0)
        step = 0

        def ov() -> Image.Image:
            return _overlay(brand, date_text, step, total)

        clip0, photo0 = visual(0, getattr(script, "title_video_query", ""), script.title_image_query)
        if not clip0 and photo0 is None and not offline:
            photo0 = photo_for(0, script.category.lower() + " news")
        o = ov()
        _title_overlay(o, script.category, script.title)
        if clip0:
            _archive_tag(o)
        segs = [Segment(o, script.hook, photo0, clip0)]

        for i, b in enumerate(script.beats, 1):
            step += 1
            if sb_seg and i == 2:   # soundbite after the first beat
                c, bite, label = sb_seg
                o = ov()
                _speaker_overlay(o, label, c.title[:120])
                segs.append(Segment(o, clip=c, soundbite=bite))
                step += 1
            c, p = visual(i, getattr(b, "video_query", ""), b.image_query)
            if not c and p is None:
                # Nothing found: never reuse a picture of someone else; use a neutral blur.
                base = photo0 or _gradient_bg()
                p = base.resize((W // 8, H // 8)).filter(ImageFilter.GaussianBlur(6)).resize((W, H))
            o = ov()
            _beat_overlay(o, b.on_screen, script.source_name)
            if c:
                _archive_tag(o)
            segs.append(Segment(o, b.narration, p, c))

        step = total - 1
        o = ov()
        _outro_overlay(o, handle)
        if clip0:
            _archive_tag(o)
        segs.append(Segment(o, script.outro, photo0, clip0))

        parts = [_render_segment(s, work, i, voice) for i, s in enumerate(segs)]
        (work / "parts.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", "parts.txt", "-c", "copy", "-movflags", "+faststart", str(out_path.resolve())],
            check=True, cwd=work,
        )
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.0", "-i", str(out_path.resolve()),
                        "-frames:v", "1", str(out_path.with_suffix(".jpg").resolve())], check=True)
    return out_path, list(dict.fromkeys(credits))
