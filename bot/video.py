"""Render a 1080x1920 news Reel.

- Full-bleed real footage/photos (no letterbox bands). Photos slowly pan.
- Never misleading: event footage only if it was shot in the last few days;
  people/places/things use file photos/footage, clearly tagged "FILE PHOTO" /
  "FILE FOOTAGE". If nothing suitable exists, a neutral blurred background.
- One continuous voice-over with word timings -> word-by-word captions with the
  spoken word highlighted, like popular news Reels.
- Optional soundbite: a speech clip from THIS story with its original audio
  and English subtitles.
"""

from __future__ import annotations

import datetime as dt
import re

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import footage, images, tts
from .footage import Clip

W, H = 1080, 1920
FPS = 30
EVENT_DAYS = 3        # "event" footage must be this recent

NAVY_TOP, NAVY_BOTTOM = (22, 40, 78), (6, 12, 28)
RED = (214, 32, 39)
WHITE = (255, 255, 255)
YELLOW = (255, 214, 0)
MUTED = (215, 220, 232)
LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.png"

FONTS = {
    True: ["/usr/share/fonts/opentype/inter/InterDisplay-ExtraBold.otf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    False: ["/usr/share/fonts/opentype/inter/InterDisplay-SemiBold.otf",
            "/usr/share/fonts/opentype/inter/InterDisplay-Medium.otf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
}


def _font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    for p in FONTS[bold]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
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


# ---------- visuals ----------

@dataclass
class Shot:
    clip: Clip | None = None
    photo: Image.Image | None = None   # full photo (any aspect), panned at render time
    tag: str = ""                      # "FILE PHOTO" / "FILE FOOTAGE" / ""
    blurred: bool = False


def _gradient_bg() -> Image.Image:
    col = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        col.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(NAVY_TOP, NAVY_BOTTOM)))
    return col.resize((W, H))


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / img.width, h / img.height)
    r = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), Image.LANCZOS)
    x, y = (r.width - w) // 2, (r.height - h) // 2
    return r.crop((x, y, x + w, y + h))


EVENTISH = re.compile(
    r"\b(visit|meeting|summit|conference|press|speech|statement|protest|rally|march|president|minister|"
    r"chancellor|king|queen|prince|ceremony|official|interview|election|vote|war|attack|strike|riot|"
    r"funeral|parade|talks|signing|delegation|session|parliament|congress|senate|debate|campaign|"
    r"explosion|fire|flood|earthquake|accident|crash)\b", re.I)


def resolve_visual(kind: str, query: str, work: Path, space: bool, credits: list[str]) -> Shot | None:
    kind = (kind or "thing").lower()
    if not query:
        return None
    if query.startswith("URL:") and re.search(r"\.(jpe?g|png|webp)(#|$)", query, re.I):
        p = images.find_photo(query)
        if p:
            credits.append(p.credit)
            return Shot(photo=p.image, tag=p.credit.upper())
        return None
    if query.startswith("URL:"):
        c = footage.find_clip(query, work)
        if c:
            credits.append(c.credit)
            return Shot(clip=c, tag=c.credit.upper())
        return None
    if kind == "event":
        c = footage.find_clip(query, work, recent_days=EVENT_DAYS)
        if c:
            credits.append(c.credit)
            # an exact 'File:' clip chosen by the writer may be older: label it as file footage
            old = c.date is not None and (dt.date.today() - c.date).days > EVENT_DAYS + 2
            return Shot(clip=c, tag="FILE FOOTAGE" if old else "")
        p = images.find_photo(query, recent_days=EVENT_DAYS)
        if p:
            credits.append(p.credit)
            return Shot(photo=p.image)
        return None
    if kind == "person":
        p = images.find_photo(query, person=True)
        if p:
            credits.append(p.credit)
            return Shot(photo=p.image, tag="FILE PHOTO")
        return None
    # place / thing: old footage of a DIFFERENT event (a visit, a summit, a protest...) would mislead,
    # so only neutral footage of the place/thing itself is allowed.
    c = footage.find_clip(query, work, space=space)
    if c and EVENTISH.search(f"{c.title} {c.credit}"):
        print(f"Skipped file footage that shows another event: {c.title}")
        c = None
    if c:
        credits.append(c.credit)
        return Shot(clip=c, tag="FILE FOOTAGE")
    p = images.find_photo(query, space=space, allow_stock=(kind == "thing"))
    if p:
        credits.append(p.credit)
        return Shot(photo=p.image, tag="FILE PHOTO")
    return None


def _neutral(from_shot: Shot | None) -> Shot:
    """Blurred backdrop: shows nothing specific, so it can't mislead."""
    base = from_shot.photo if from_shot and from_shot.photo is not None else _gradient_bg()
    blur = _cover(base, W // 8, H // 8).filter(ImageFilter.GaussianBlur(5)).resize((W, H), Image.LANCZOS)
    return Shot(photo=blur, blurred=True)


# ---------- overlays ----------
#
# Layout (inspired by broadcaster Reels): footage on top, a red caption band,
# and a navy brand zone at the bottom (where Instagram puts its own UI anyway).

MEDIA_H = 1240                  # footage area height
BAND_Y, BAND_H = MEDIA_H, 176   # red caption band
NAVY = (12, 24, 52)
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_FONT_CACHE: dict = {}


def _anton(size: int) -> ImageFont.FreeTypeFont:
    key = ("anton", size)
    if key not in _FONT_CACHE:
        p = FONT_DIR / "Anton-Regular.ttf"
        _FONT_CACHE[key] = ImageFont.truetype(str(p), size) if p.exists() else _font(True, size)
    return _FONT_CACHE[key]


def _oswald(size: int, weight: str = "SemiBold") -> ImageFont.FreeTypeFont:
    key = ("oswald", size, weight)
    if key not in _FONT_CACHE:
        p = FONT_DIR / "Oswald[wght].ttf"
        if p.exists():
            f = ImageFont.truetype(str(p), size)
            f.set_variation_by_name(weight)
        else:
            f = _font(weight in ("SemiBold", "Bold"), size)
        _FONT_CACHE[key] = f
    return _FONT_CACHE[key]


_BRAND_ZONE: Image.Image | None = None


def _brand_zone() -> Image.Image:
    """Navy zone below the band with subtle diagonal stripes (cached)."""
    global _BRAND_ZONE
    if _BRAND_ZONE is None:
        h = H - BAND_Y - BAND_H
        z = Image.new("RGBA", (W, h), NAVY + (255,))
        d = ImageDraw.Draw(z)
        for k in range(-h, W + h, 46):
            d.polygon([(k, h), (k + 18, h), (k + 18 + h, 0), (k + h, 0)], fill=(18, 34, 70, 255))
        # soft light from the band edge
        g = Image.new("L", (1, h))
        for y in range(h):
            g.putpixel((0, y), int(70 * max(0.0, 1 - y / 260)))
        glow = Image.new("RGBA", (W, h), (40, 70, 140, 0))
        glow.putalpha(g.resize((W, h)))
        z.alpha_composite(glow)
        _BRAND_ZONE = z
    return _BRAND_ZONE


def _top_shade() -> Image.Image:
    a = Image.new("L", (1, 300))
    for y in range(300):
        a.putpixel((0, y), int(170 * (1 - y / 300) ** 1.6))
    layer = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
    layer.putalpha(a.resize((W, 300)))
    return layer


_SHADE: Image.Image | None = None
_LOGO: Image.Image | None = None


def _logo(size: int) -> Image.Image | None:
    if not LOGO.exists():
        return None
    img = Image.open(LOGO).convert("RGBA").resize((size, size), Image.LANCZOS)
    m = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    img.putalpha(m.resize((size, size), Image.LANCZOS))
    return img


def _label(d: ImageDraw.ImageDraw, x: int, y: int, text: str, size: int = 44,
           fill=(10, 14, 24, 215), color=WHITE, bullet=RED) -> int:
    """Dark rounded label with a red bullet. Returns its width."""
    f = _oswald(size, "Medium")
    tw = d.textlength(text, font=f)
    pad, bw = 22, (16 if bullet else 0)
    wdt = int(tw + 2 * pad + (bw + 14 if bullet else 0))
    d.rounded_rectangle((x, y, x + wdt, y + size + 30), radius=8, fill=fill)
    tx = x + pad
    if bullet:
        cy = y + (size + 30) // 2
        d.rectangle((tx, cy - bw // 2, tx + bw, cy + bw // 2), fill=bullet)
        tx += bw + 14
    d.text((tx, y + 9), text, font=f, fill=color)
    return wdt


def _base_overlay(brand: str, date_text: str, tag: str, label: str = "", source: str = "") -> Image.Image:
    """Everything that stays still during a segment (no captions)."""
    global _SHADE
    if _SHADE is None:
        _SHADE = _top_shade()
    o = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    o.alpha_composite(_SHADE, (0, 0))
    o.alpha_composite(_brand_zone(), (0, BAND_Y + BAND_H))
    d = ImageDraw.Draw(o)
    d.rectangle((0, BAND_Y, W, BAND_Y + BAND_H), fill=RED + (255,))
    d.rectangle((0, BAND_Y, W, BAND_Y + 5), fill=(255, 255, 255, 70))
    x = 54
    global _LOGO
    if _LOGO is None:
        _LOGO = _logo(84)
    if _LOGO:
        o.alpha_composite(_LOGO, (54, 96))
        x = 54 + 84 + 20
    d.text((x, 96), brand, font=_anton(46), fill=WHITE)
    d.text((x, 150), date_text.upper(), font=_oswald(26, "Regular"), fill=MUTED)
    if tag:
        f = _oswald(26, "Medium")
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((W - 54 - tw - 32, 112, W - 54, 160), radius=8, fill=(0, 0, 0, 150))
        d.text((W - 54 - tw - 16, 118), tag, font=f, fill=MUTED)
    if label:
        _label(d, 54, MEDIA_H - 112, label.upper())
    if source:
        d.text((54, BAND_Y + BAND_H + 34), f"SOURCE: {source.upper()}", font=_oswald(28, "Regular"),
               fill=(150, 165, 200))
    return o


def _headline(o: Image.Image, text: str, kicker: str = "", reveal: float = 1.0) -> None:
    """Opening headline on the footage. `reveal` 0..1 types it in letter by letter."""
    d = ImageDraw.Draw(o)
    f = _anton(104)
    lines = _wrap(d, text.upper(), f, W - 120)[:4]
    total = sum(len(l) for l in lines) or 1
    shown = int(round(total * reveal))
    y = MEDIA_H - 60 - len(lines) * 118
    if kicker:
        kf = _oswald(34, "SemiBold")
        tw = d.textlength(kicker.upper(), font=kf)
        d.rectangle((54, y - 74, 54 + tw + 36, y - 20), fill=RED)
        d.text((72, y - 72), kicker.upper(), font=kf, fill=WHITE)
    # dark box behind the headline for contrast on any footage
    if shown:
        maxw = max(d.textlength(l, font=f) for l in lines)
        d.rectangle((40, y - 8, 40 + maxw + 40, y + len(lines) * 118 + 4), fill=(8, 12, 22, 190))
    for line in lines:
        part = line[:max(0, shown)]
        shown -= len(line)
        d.text((60, y), part, font=f, fill=WHITE)
        y += 118


def _caption(o: Image.Image, words: list[str], active: int | None) -> None:
    """2-3 words in the red band, big condensed capitals (spoken word slightly brighter)."""
    d = ImageDraw.Draw(o)
    text = " ".join(words).upper()
    size = 104
    while size > 56 and d.textlength(text, font=_anton(size)) > W - 100:
        size -= 4
    f = _anton(size)
    space = d.textlength(" ", font=f)
    x = (W - d.textlength(text, font=f)) / 2
    y = BAND_Y + (BAND_H - size * 1.18) / 2 - 4
    for i, w in enumerate(words):
        w = w.upper()
        d.text((x, y), w, font=f, fill=WHITE if (active is None or i <= active) else (255, 200, 200))
        x += d.textlength(w, font=f) + space


def _band_subtitle(o: Image.Image, text: str) -> None:
    """Translated soundbite line in the band (up to 2 lines)."""
    d = ImageDraw.Draw(o)
    for size in (60, 54, 48, 42):
        f = _oswald(size, "SemiBold")
        lines = _wrap(d, text, f, W - 100)
        if len(lines) <= 2:
            break
    lines = lines[:2]
    lh = size * 1.22
    y = BAND_Y + (BAND_H - lh * len(lines)) / 2 - 6
    for line in lines:
        tw = d.textlength(line, font=f)
        d.text(((W - tw) / 2, y), line, font=f, fill=WHITE)
        y += lh


def _end_card(brand: str, handle: str, scale: float = 1.0) -> Image.Image:
    """Final card: logo + follow call, over the brand background."""
    o = Image.new("RGBA", (W, H), NAVY + (255,))
    z = _brand_zone()
    for y0 in range(0, H, z.height):
        o.alpha_composite(z, (0, y0))
    d = ImageDraw.Draw(o)
    size = max(8, int(380 * scale))
    lg = _logo(size)
    if lg:
        o.alpha_composite(lg, ((W - size) // 2, 300 + (380 - size) // 2))
    if scale >= 0.98:
        f = _anton(120)
        for text, y, font, col in [("FOLLOW", 740, f, WHITE),
                                   (handle or "@globe60sec", 880, _anton(84), YELLOW),
                                   ("THE WORLD IN 60 SECONDS", 1000, _oswald(40, "Medium"), MUTED)]:
            tw = d.textlength(text, font=font)
            d.text(((W - tw) / 2, y), text, font=font, fill=col)
    d.rectangle((0, BAND_Y, W, BAND_Y + BAND_H), fill=RED + (255,))
    return o


def _chunks(words: list, max_words: int = 3) -> list[list]:
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or w.text.rstrip()[-1:] in ".!?,;:":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _wipe(img: Image.Image, t: float, dur: float = 0.28) -> Image.Image:
    """Red diagonal swipe across the footage at the start of a segment."""
    p = t / dur
    if p >= 1:
        return img
    fr = img.copy()
    d = ImageDraw.Draw(fr)
    x = -700 + p * (W + 1400)
    d.polygon([(x, 0), (x + 260, 0), (x + 260 - 420, MEDIA_H), (x - 420, MEDIA_H)], fill=RED + (255,))
    d.polygon([(x + 280, 0), (x + 310, 0), (x + 310 - 420, MEDIA_H), (x + 280 - 420, MEDIA_H)],
              fill=YELLOW + (255,))
    return fr


# ---------- rendering ----------

@dataclass
class Segment:
    overlay: Image.Image
    shot: Shot
    audio: Path | None = None           # narration mp3 (part) ...
    a_start: float = 0.0                # ... and where this segment starts/ends in it
    a_end: float = 0.0
    words: list | None = None           # tts.Word list, times relative to a_start
    soundbite: object | None = None     # soundbite.Soundbite (uses shot.clip's own audio)
    anim: object | None = None          # f(t) -> overlay for the first `anim_dur` seconds
    anim_dur: float = 0.0


def _overlay_track(seg: Segment, dur: float, work: Path, idx: int) -> Path:
    # (start, end, draw) where draw(base) adds captions/subtitles to a copy of base
    timeline: list[tuple[float, float, object]] = []
    if seg.soundbite is not None:
        for a, b, text in seg.soundbite.lines:
            timeline.append((a, b, lambda base, text=text: _band_subtitle(base, text)))
    else:
        words = seg.words or []
        for chunk in _chunks(words):
            texts = [w.text for w in chunk]
            for j, w in enumerate(chunk):
                if j + 1 < len(chunk):
                    nxt = chunk[j + 1].start
                else:  # hold the chunk until the next one starts (or the segment ends)
                    k = words.index(w)
                    nxt = words[k + 1].start if k + 1 < len(words) else dur
                a = chunk[0].start if j == 0 else w.start
                timeline.append((a, nxt, lambda base, texts=texts, j=j: _caption(base, texts, j)))
    # make it gap-free from 0 to dur
    entries: list[tuple[float, float, object]] = []
    t = 0.0
    for a, b, fn in sorted(timeline, key=lambda e: e[0]):
        a, b = max(a, t), min(b, dur)
        if a > t + 0.02:
            entries.append((t, a, None))
        if b - a > 0.02:
            entries.append((a, b, fn))
            t = b
    if dur > t + 0.02 or not entries:
        entries.append((t, max(dur, t + 0.04), None))

    frames: list[tuple[Image.Image, float]] = []
    step = 1 / FPS
    for a, b, fn in entries:
        x = a
        while x < b - 1e-6:
            animated = seg.anim is not None and x < seg.anim_dur
            y = min(b, x + step) if animated else b
            base = seg.anim(x) if animated else seg.overlay
            img = base.copy()
            if fn:
                fn(img)
            if x < 0.28 and seg.soundbite is None and idx > 0:
                img = _wipe(img, x)
                y = min(y, x + step)
            frames.append((img, y - x))
            x = y

    lines = []
    for j, (img, d) in enumerate(frames):
        fp = work / f"ov{idx}_{j}.png"
        img.save(fp, compress_level=1)
        lines += [f"file '{fp.name}'", f"duration {max(d, 0.001):.4f}"]
    lines.append(f"file '{fp.name}'")
    lst = work / f"ov{idx}.txt"
    lst.write_text("\n".join(lines) + "\n")
    return lst


def _bg_input(shot: Shot, dur: float, work: Path, idx: int, start: float | None = None,
              loop: bool = True) -> tuple[list[str], str]:
    """ffmpeg input args + filter producing a full-bleed WxH background as [bg]."""
    if shot.clip is not None:
        ss = start if start is not None else \
            (shot.clip.duration * 0.15 if shot.clip.duration > dur * 1.6 else 0)
        args = (["-stream_loop", "-1"] if loop else []) + ["-ss", f"{ss:.2f}", "-i", str(shot.clip.path)]
        # Vertical social videos (e.g. White House) carry their own title text at the
        # top and bottom: cut those bands off so they don't clash with ours.
        cp = shot.clip.path if Path(shot.clip.path).is_absolute() else work / shot.clip.path
        if _is_vertical(cp):
            # Keep only the footage strip (their title above, subtitles/logo below are cut),
            # shown full width over a blurred copy of itself.
            filt = (f"[0:v]crop=iw:ih*0.27:0:ih*0.345,setsar=1,split[a][b];"
                    f"[a]scale={W // 4}:{MEDIA_H // 4}:force_original_aspect_ratio=increase,"
                    f"crop={W // 4}:{MEDIA_H // 4},boxblur=12:2,scale={W}:{MEDIA_H}[blur];"
                    f"[b]scale={W}:-2[fg];[blur][fg]overlay=0:(H-h)/2,setsar=1,fps={FPS},"
                    f"pad={W}:{H}:0:0:black[bg]")
            return args, filt
        filt = (f"[0:v]scale={W}:{MEDIA_H}:force_original_aspect_ratio=increase,crop={W}:{MEDIA_H},"
                f"setsar=1,fps={FPS},pad={W}:{H}:0:0:black[bg]")
        return args, filt
    img = shot.photo if shot.photo is not None else _gradient_bg()
    # Scale so the photo covers the frame with ~10% room, then pan across it.
    s = max(2 * W / img.width, 2 * MEDIA_H / img.height) * (1.0 if shot.blurred else 1.10)
    big = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    p = work / f"bg{idx}.jpg"
    big.convert("RGB").save(p, quality=90)
    dx, dy = big.width - 2 * W, big.height - 2 * MEDIA_H
    xexpr = f"{dx}*(1-t/{dur:.3f})" if idx % 2 else f"{dx}*t/{dur:.3f}"
    args = ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", p.name]
    filt = (f"[0:v]crop={2 * W}:{2 * MEDIA_H}:x='{xexpr}':y='{dy}/2',scale={W}:{MEDIA_H},setsar=1,"
            f"fps={FPS},pad={W}:{H}:0:0:black[bg]")
    return args, filt


def _is_vertical(path: Path) -> bool:
    if Path(path).stem.endswith("_crop"):   # hand-cropped web clip: use it as framed
        return False
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
        return h >= 0.9 * w   # vertical or square social-media layouts
    except ValueError:
        return False


def _render_segment(seg: Segment, work: Path, idx: int) -> Path:
    out = work / f"seg{idx}.mp4"
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-r", str(FPS),
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"]

    if seg.soundbite is not None:
        sb = seg.soundbite
        dur = sb.end - sb.start
        ov = _overlay_track(seg, dur, work, idx)
        bg_args, bg_filt = _bg_input(seg.shot, dur, work, idx, start=sb.start, loop=False)
        graph = (bg_filt + ";" + f"[1:v]fps={FPS},format=rgba[ov];[bg][ov]overlay=0:0,"
                 "fade=t=in:st=0:d=0.2[v];"
                 "[0:a]loudnorm=I=-16:TP=-1.5,afade=t=in:d=0.15,"
                 f"afade=t=out:st={max(dur - 0.3, 0):.2f}:d=0.3[a]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *bg_args,
                        "-f", "concat", "-safe", "0", "-i", ov.name,
                        "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *enc,
                        "-t", f"{dur:.3f}", out.name], check=True, cwd=work)
        return out

    dur = seg.a_end - seg.a_start
    ov = _overlay_track(seg, dur, work, idx)
    bg_args, bg_filt = _bg_input(seg.shot, dur, work, idx)
    if seg.audio is None:  # silent card
        graph = bg_filt + ";" + f"[1:v]fps={FPS},format=rgba[ov];[bg][ov]overlay=0:0[v]"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *bg_args,
                        "-f", "concat", "-safe", "0", "-i", ov.name,
                        "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
                        "-filter_complex", graph, "-map", "[v]", "-map", "2:a", *enc,
                        "-t", f"{dur:.3f}", out.name], check=True, cwd=work)
        return out
    graph = bg_filt + ";" + f"[1:v]fps={FPS},format=rgba[ov];[bg][ov]overlay=0:0[v]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *bg_args,
                    "-f", "concat", "-safe", "0", "-i", ov.name,
                    "-ss", f"{seg.a_start:.3f}", "-t", f"{dur:.3f}", "-i", str(seg.audio),
                    "-filter_complex", graph, "-map", "[v]", "-map", "2:a", *enc,
                    "-af", "apad", "-t", f"{dur:.3f}", out.name], check=True, cwd=work)
    return out


def _continuous_audio(ordered: list, files: list[Path], work: Path, out: Path) -> None:
    """Replace the per-segment audio with one continuous track: consecutive narration segments
    are taken as one uninterrupted stretch of the voice file (no re-encode seams between shots)."""
    runs: list[list] = []  # [kind, src, start, end]
    for seg, f in zip(ordered, files):
        if seg.soundbite is None and seg.audio is not None:
            last = runs[-1] if runs else None
            if last and last[0] == "voice" and last[1] == seg.audio and abs(last[3] - seg.a_start) < 1e-3:
                last[3] = seg.a_end
            else:
                runs.append(["voice", seg.audio, seg.a_start, seg.a_end])
        else:
            runs.append(["seg", f, 0.0, None])
    args, chains = [], []
    for k, (kind, src, a, b) in enumerate(runs):
        args += ["-i", str(src)]
        if kind == "voice":
            chains.append(f"[{k + 1}:a]atrim={a:.4f}:{b:.4f},asetpts=PTS-STARTPTS,"
                          f"apad=whole_dur={b - a:.4f},aresample=44100,aformat=channel_layouts=stereo[a{k}]")
        else:
            chains.append(f"[{k + 1}:a]aresample=44100,aformat=channel_layouts=stereo[a{k}]")
    graph = ";".join(chains) + ";" + "".join(f"[a{k}]" for k in range(len(runs))) + \
        f"concat=n={len(runs)}:v=0:a=1[a]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "joined.mp4", *args,
                    "-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)],
                   check=True, cwd=work)


def _split_part(texts: list[str], speech) -> list[tuple[float, float, list]]:
    """Map each text (segment) to its time range and words inside one spoken part."""
    tokens = [t.split() for t in texts]
    n_tok = sum(len(t) for t in tokens) or 1
    words = speech.words
    ratio = len(words) / n_tok
    bounds, k = [], 0
    for t in tokens:
        bounds.append(round(k * ratio))
        k += len(t)
    bounds.append(len(words))
    starts = []
    for i in range(len(tokens)):
        ws = words[bounds[i]:bounds[i + 1]]
        starts.append(0.0 if i == 0 else (max(ws[0].start - 0.05, 0) if ws else None))
    for i in range(len(starts)):  # segments without words: start where the previous one did
        if starts[i] is None:
            starts[i] = starts[i - 1]
    ends = starts[1:] + [speech.duration]
    result = []
    for i, toks in enumerate(tokens):
        ws = words[bounds[i]:bounds[i + 1]]
        rel = [tts.Word(w.start - starts[i], w.end - starts[i], w.text) for w in ws]
        if len(rel) == len(toks):  # keep the script's own spelling/punctuation
            for w, tok in zip(rel, toks):
                w.text = tok
        result.append((starts[i], ends[i], rel))
    return result


def render(script, out_path: Path, date_text: str, handle: str = "",
           voice: str = tts.DEFAULT_VOICE, brand: str = "GLOBE 60",
           offline_shots: dict[int, Shot] | None = None) -> tuple[Path, list[str]]:
    """Returns (video path, footage/photo credits).
    `offline_shots` skips all footage/photo search (local layout tests)."""
    credits: list[str] = []
    space = script.category.upper() in ("SPACE", "SCIENCE")
    if getattr(script, "format", "narrated") == "clip":
        return _render_clip(script, out_path, date_text, handle, brand, credits)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        def shot_for(i: int, v) -> Shot | None:
            if offline_shots is not None:
                return offline_shots.get(i)
            return resolve_visual(v.kind, v.query, work, space, credits)

        # Soundbites: only clips of THIS story (recent), of the named speaker, or exactly chosen ones.
        bites = []   # (after_beat, clip, Soundbite, label)
        sb = getattr(script, "soundbite", None)
        all_sb = ([sb] if sb else []) + list(getattr(script, "extra_soundbites", []) or [])
        for sb_i in (all_sb if offline_shots is None else []):
            exact = sb_i.video_query.startswith("URL:") or \
                (sb_i.video_query.startswith("File:") and bool(getattr(sb_i, "context", "")))
            c = footage.find_clip(sb_i.video_query, work, min_secs=8,
                                  recent_days=None if exact else EVENT_DAYS)
            if not c:
                print(f"Soundbite: no clip of {sb_i.speaker} found; skipped")
                continue
            if not sb_i.video_query.startswith("URL:") and \
                    sb_i.speaker.split()[-1].lower() not in (c.title + c.credit).lower():
                print(f"Soundbite clip {c.title!r} does not name {sb_i.speaker}; skipped")
                continue
            from . import soundbite
            if getattr(sb_i, "lines", None):
                end = min(c.duration, max(e for _, e, _ in sb_i.lines) + 0.4)
                bite = soundbite.Soundbite(0.0, end, "manual", [tuple(x) for x in sb_i.lines])
            else:
                try:
                    bite = soundbite.extract(c, work, max_len=25 if exact else 14)
                except Exception as e:
                    print(f"Soundbite failed: {e}")
                    bite = None
            if not bite:
                print("Soundbite: no clear stretch of speech found; skipped")
                continue
            credits.append(c.credit)
            when = f" · {sb_i.context.upper()}" if getattr(sb_i, "context", "") else ""
            after_i = max(1, min(int(getattr(sb_i, "after_beat", 1) or 1), len(script.beats)))
            tag = c.credit.upper() if sb_i.video_query.startswith("URL:") else ""
            bites.append((after_i, c, bite, f"{sb_i.speaker.upper()}{when}", tag))
        bites.sort(key=lambda x: x[0])

        title_shot = shot_for(0, script.title_visual)
        texts = [script.hook] + [b.narration for b in script.beats] + [script.outro]
        shots = [title_shot or _neutral(None)]
        for i, b in enumerate(script.beats, 1):
            shots.append(shot_for(i, b.visual) or _neutral(title_shot))
        shots.append(title_shot or _neutral(None))

        overlays, anims = [], []
        for i, sh in enumerate(shots):
            if i == 0:
                base = _base_overlay(brand, date_text, sh.tag)
                full = base.copy()
                _headline(full, script.title, script.category)

                def type_in(t, base=base):
                    fr = base.copy()
                    _headline(fr, script.title, script.category, reveal=min(1.0, t / 0.9))
                    return fr
                overlays.append(full)
                anims.append((type_in, 0.9))
            elif i == len(shots) - 1:
                overlays.append(_end_card(brand, handle))
                anims.append((lambda t: _end_card(brand, handle, scale=1 - (1 - min(1.0, t / 0.45)) ** 3), 0.45))
            else:
                overlays.append(_base_overlay(brand, date_text, sh.tag, label=script.beats[i - 1].on_screen,
                                              source=script.source_name))
                anims.append((None, 0.0))

        # Voice-over: one continuous part between soundbites (each after its beat).
        cuts = sorted({after_i + 1 for after_i, *_ in bites})
        bounds = [0] + cuts + [len(texts)]
        parts = [list(range(bounds[k], bounds[k + 1])) for k in range(len(bounds) - 1) if bounds[k] < bounds[k + 1]]
        segs: list = [None] * len(texts)
        for pi, idxs in enumerate(parts):
            speech = tts.speak(" ".join(texts[i] for i in idxs), work / f"part{pi}.mp3", voice=voice)
            for i, (s, e, ws) in zip(idxs, _split_part([texts[i] for i in idxs], speech)):
                # frame-aligned cuts, so the video parts line up exactly with one continuous voice track
                s, e = round(s * FPS) / FPS, round(e * FPS) / FPS
                segs[i] = Segment(overlays[i], shots[i], speech.path, s, e, ws,
                                  anim=anims[i][0], anim_dur=anims[i][1])

        ordered = []
        for i, sg in enumerate(segs):
            ordered.append(sg)
            for after_i, c, bite, label, tag in bites:
                if after_i == i:
                    o = _base_overlay(brand, date_text, tag, label=label)
                    ordered.append(Segment(o, Shot(clip=c), soundbite=bite))

        files = [_render_segment(s, work, i) for i, s in enumerate(ordered)]
        (work / "parts.txt").write_text("".join(f"file '{p.name}'\n" for p in files))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", "parts.txt", "-c", "copy", "joined.mp4"],
            check=True, cwd=work,
        )
        _continuous_audio(ordered, files, work, out_path.resolve())
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.2", "-i", str(out_path.resolve()),
                        "-frames:v", "1", str(out_path.with_suffix(".jpg").resolve())], check=True)
    return out_path, list(dict.fromkeys(credits))


def _render_clip(script, out_path: Path, date_text: str, handle: str, brand: str,
                 credits: list[str]) -> tuple[Path, list[str]]:
    """'clip' format: one speech with its own audio + English subtitles, no voice-over."""
    from . import soundbite
    sb = script.soundbite
    if not sb:
        raise RuntimeError("clip format needs a soundbite (speaker + video_query)")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        c = footage.find_clip(sb.video_query, work, min_secs=20, recent_days=EVENT_DAYS)
        if not c or sb.speaker.split()[-1].lower() not in (c.title + c.credit).lower():
            raise RuntimeError(f"clip format: no recent free video of {sb.speaker} found")
        bite = soundbite.extract(c, work, min_len=25, max_len=58)
        if not bite:
            raise RuntimeError("clip format: no clear stretch of speech found")
        credits.append(c.credit)
        lang = "ORIGINAL AUDIO" if bite.language == "en" else f"{bite.language.upper()} → ENGLISH"
        label = f"{sb.speaker.upper()} · {lang}"
        base = _base_overlay(brand, date_text, "", label=label)
        plain = _base_overlay(brand, date_text, "")

        def anim(t):  # headline types in, stays ~3 s, then only the label remains
            if t >= 3.2:
                return base
            fr = plain.copy()
            _headline(fr, script.title, script.category, reveal=min(1.0, t / 0.9))
            return fr
        segs = [Segment(base, Shot(clip=c), soundbite=bite, anim=anim, anim_dur=3.2),
                Segment(_end_card(brand, handle), _neutral(None), audio=None, a_start=0, a_end=2.2,
                        anim=lambda t: _end_card(brand, handle, scale=1 - (1 - min(1.0, t / 0.45)) ** 3),
                        anim_dur=0.45)]
        files = [_render_segment(sg, work, i) for i, sg in enumerate(segs)]
        (work / "parts.txt").write_text("".join(f"file '{p.name}'\n" for p in files))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "parts.txt",
                        "-c", "copy", "-movflags", "+faststart", str(out_path.resolve())], check=True, cwd=work)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.2", "-i", str(out_path.resolve()),
                        "-frames:v", "1", str(out_path.with_suffix(".jpg").resolve())], check=True)
    return out_path, list(dict.fromkeys(credits))
