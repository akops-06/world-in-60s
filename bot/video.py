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
    if kind == "event":
        c = footage.find_clip(query, work, recent_days=EVENT_DAYS)
        if c:
            credits.append(c.credit)
            return Shot(clip=c)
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

def _shade_layer() -> Image.Image:
    """Soft dark gradients at the top and bottom so text reads on any footage."""
    a = Image.new("L", (1, H))
    for y in range(H):
        t = y / (H - 1)
        top = max(0.0, 1 - t / 0.30) ** 1.4
        bottom = max(0.0, (t - 0.50) / 0.50) ** 1.3
        a.putpixel((0, y), int(255 * min(0.82, 0.78 * max(top, bottom) + 0.08)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.putalpha(a.resize((W, H)))
    return layer


_SHADE: Image.Image | None = None
_LOGO: Image.Image | None = None


def _logo(size: int) -> Image.Image | None:
    global _LOGO
    if _LOGO is None and LOGO.exists():
        img = Image.open(LOGO).convert("RGBA").resize((size, size), Image.LANCZOS)
        m = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(m).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        img.putalpha(m.resize((size, size), Image.LANCZOS))
        _LOGO = img
    return _LOGO


def _base_overlay(brand: str, date_text: str, tag: str) -> Image.Image:
    global _SHADE
    if _SHADE is None:
        _SHADE = _shade_layer()
    o = _SHADE.copy()
    d = ImageDraw.Draw(o)
    x = 60
    lg = _logo(92)
    if lg:
        o.alpha_composite(lg, (60, 110))
        x = 60 + 92 + 22
    d.text((x, 118), brand, font=_font(True, 44), fill=WHITE)
    d.text((x, 170), date_text, font=_font(False, 30), fill=MUTED)
    if tag:
        f = _font(True, 28)
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((W - 60 - tw - 32, 128, W - 60, 180), radius=10, fill=(0, 0, 0, 150))
        d.text((W - 60 - tw - 16, 139), tag, font=f, fill=MUTED)
    return o


def _headline(o: Image.Image, text: str, kicker: str = "") -> None:
    d = ImageDraw.Draw(o)
    y = 290
    if kicker:
        f = _font(True, 40)
        tw = d.textlength(kicker.upper(), font=f)
        d.rounded_rectangle((60, y, 60 + tw + 36, y + 62), radius=8, fill=RED)
        d.text((78, y + 8), kicker.upper(), font=f, fill=WHITE)
        y += 86
    f = _font(True, 76)
    for line in _wrap(d, text.upper(), f, W - 150):
        d.text((60, y), line, font=f, fill=WHITE, stroke_width=4, stroke_fill=(0, 0, 0))
        y += 90


def _source(o: Image.Image, source: str) -> None:
    d = ImageDraw.Draw(o)
    d.text((60, H - 330), f"Source: {source}", font=_font(False, 30), fill=MUTED,
           stroke_width=2, stroke_fill=(0, 0, 0))


def _caption(o: Image.Image, words: list[str], active: int | None) -> None:
    """Big centered caption; the spoken word is highlighted."""
    d = ImageDraw.Draw(o)
    f = _font(True, 82)
    space = d.textlength(" ", font=f)
    lines, line, lw = [], [], 0.0
    for i, w in enumerate(words):
        ww = d.textlength(w, font=f)
        if line and lw + space + ww > W - 220:
            lines.append((line, lw))
            line, lw = [], 0.0
        lw = lw + (space if line else 0) + ww
        line.append((i, w, ww))
    if line:
        lines.append((line, lw))
    y = 1150 - (len(lines) - 1) * 50
    for items, width in lines:
        x = (W - width) / 2
        for i, w, ww in items:
            d.text((x, y), w, font=f, fill=YELLOW if i == active else WHITE,
                   stroke_width=7, stroke_fill=(0, 0, 0))
            x += ww + space
        y += 100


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


def _overlay_track(seg: Segment, dur: float, work: Path, idx: int) -> Path:
    entries: list[tuple[Image.Image, float]] = []
    if seg.soundbite is not None:
        t = 0.0
        for a, b, text in seg.soundbite.lines:
            if a > t + 0.05:
                entries.append((seg.overlay, a - t))
            fr = seg.overlay.copy()
            d = ImageDraw.Draw(fr)
            f = _font(True, 60)
            y = 1100
            for line in _wrap(d, text, f, W - 200)[:4]:
                tw = d.textlength(line, font=f)
                d.text(((W - tw) / 2, y), line, font=f, fill=WHITE, stroke_width=6, stroke_fill=(0, 0, 0))
                y += 76
            entries.append((fr, b - max(a, t)))
            t = b
        if dur > t:
            entries.append((seg.overlay, dur - t))
    else:
        words = seg.words or []
        t = 0.0
        for chunk in _chunks(words):
            texts = [w.text for w in chunk]
            for j, w in enumerate(chunk):
                if j + 1 < len(chunk):
                    nxt = chunk[j + 1].start
                else:  # hold the chunk until the next one starts (or the segment ends)
                    k = words.index(w)
                    nxt = words[k + 1].start if k + 1 < len(words) else dur
                nxt = min(max(nxt, t), dur)
                if nxt - t <= 0.02:
                    continue
                fr = seg.overlay.copy()
                _caption(fr, texts, j)
                entries.append((fr, nxt - t))
                t = nxt
        if dur > t + 0.02 or not entries:
            entries.append((seg.overlay, max(dur - t, 0.04)))

    lines = []
    for j, (img, d) in enumerate(entries):
        fp = work / f"ov{idx}_{j}.png"
        img.save(fp, compress_level=1)
        lines += [f"file '{fp.name}'", f"duration {max(d, 0.034):.3f}"]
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
        trim = "crop=iw:ih*0.66:0:ih*0.20," if _is_vertical(shot.clip.path) else ""
        filt = (f"[0:v]{trim}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"setsar=1,fps={FPS}[bg]")
        return args, filt
    img = shot.photo if shot.photo is not None else _gradient_bg()
    # Scale so the photo covers the frame with ~10% room, then pan across it.
    s = max(2 * W / img.width, 2 * H / img.height) * (1.0 if shot.blurred else 1.10)
    big = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    p = work / f"bg{idx}.jpg"
    big.save(p, quality=90)
    dx, dy = big.width - 2 * W, big.height - 2 * H
    xexpr = f"{dx}*(1-t/{dur:.3f})" if idx % 2 else f"{dx}*t/{dur:.3f}"
    args = ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", p.name]
    filt = f"[0:v]crop={2 * W}:{2 * H}:x='{xexpr}':y='{dy}/2',scale={W}:{H},setsar=1,fps={FPS}[bg]"
    return args, filt


def _is_vertical(path: Path) -> bool:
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
    graph = bg_filt + ";" + f"[1:v]fps={FPS},format=rgba[ov];[bg][ov]overlay=0:0[v]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *bg_args,
                    "-f", "concat", "-safe", "0", "-i", ov.name,
                    "-ss", f"{seg.a_start:.3f}", "-t", f"{dur:.3f}", "-i", str(seg.audio),
                    "-filter_complex", graph, "-map", "[v]", "-map", "2:a", *enc,
                    "-af", "apad", "-t", f"{dur:.3f}", out.name], check=True, cwd=work)
    return out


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

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        def shot_for(i: int, v) -> Shot | None:
            if offline_shots is not None:
                return offline_shots.get(i)
            return resolve_visual(v.kind, v.query, work, space, credits)

        # Soundbite: only a clip of THIS story (recent), of the named speaker.
        bite_seg = None
        sb = getattr(script, "soundbite", None)
        if sb and offline_shots is None:
            c = footage.find_clip(sb.video_query, work, min_secs=8, recent_days=EVENT_DAYS)
            if not c:
                print(f"Soundbite: no recent clip of {sb.speaker} found; skipped")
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
                if not bite:
                    print("Soundbite: no clear stretch of speech found; skipped")
                if bite:
                    credits.append(c.credit)
                    lang = "ORIGINAL AUDIO" if bite.language == "en" else f"{bite.language.upper()} → ENGLISH"
                    bite_seg = (c, bite, f"{sb.speaker.upper()} · {lang}")

        title_shot = shot_for(0, script.title_visual)
        texts = [script.hook] + [b.narration for b in script.beats] + [script.outro]
        shots = [title_shot or _neutral(None)]
        for i, b in enumerate(script.beats, 1):
            shots.append(shot_for(i, b.visual) or _neutral(title_shot))
        shots.append(title_shot or _neutral(None))

        overlays = []
        for i, sh in enumerate(shots):
            o = _base_overlay(brand, date_text, sh.tag)
            if i == 0:
                _headline(o, script.title, script.category)
            elif i == len(shots) - 1:
                d = ImageDraw.Draw(o)
                d.text((60, 330), "FOLLOW", font=_font(True, 92), fill=WHITE,
                       stroke_width=4, stroke_fill=(0, 0, 0))
                d.text((60, 440), handle or "@globe60sec", font=_font(True, 70), fill=YELLOW,
                       stroke_width=4, stroke_fill=(0, 0, 0))
            else:
                _headline(o, script.beats[i - 1].on_screen)
                _source(o, script.source_name)
            overlays.append(o)

        # Voice-over: one part, or two parts around the soundbite (after beat 1).
        split_at = 2 if bite_seg else len(texts)
        parts = [list(range(0, split_at))] + ([list(range(split_at, len(texts)))] if bite_seg else [])
        segs: list = [None] * len(texts)
        for pi, idxs in enumerate(parts):
            speech = tts.speak(" ".join(texts[i] for i in idxs), work / f"part{pi}.mp3", voice=voice)
            for i, (s, e, ws) in zip(idxs, _split_part([texts[i] for i in idxs], speech)):
                segs[i] = Segment(overlays[i], shots[i], speech.path, s, e, ws)

        ordered = list(segs)
        if bite_seg:
            c, bite, label = bite_seg
            o = _base_overlay(brand, date_text, "")
            d = ImageDraw.Draw(o)
            f = _font(True, 40)
            tw = d.textlength(label, font=f)
            d.rounded_rectangle((60, 300, 60 + tw + 44, 368), radius=10, fill=RED)
            d.text((82, 310), label, font=f, fill=WHITE)
            ordered.insert(2, Segment(o, Shot(clip=c), soundbite=bite))

        files = [_render_segment(s, work, i) for i, s in enumerate(ordered)]
        (work / "parts.txt").write_text("".join(f"file '{p.name}'\n" for p in files))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", "parts.txt", "-c", "copy", "-movflags", "+faststart", str(out_path.resolve())],
            check=True, cwd=work,
        )
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.8", "-i", str(out_path.resolve()),
                        "-frames:v", "1", str(out_path.with_suffix(".jpg").resolve())], check=True)
    return out_path, list(dict.fromkeys(credits))
