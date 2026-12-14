"""Build profile-picture options from NASA's real "Blue Marble" photo
(Apollo 17, AS17-148-22727, public domain). Run in GitHub Actions:
Actions -> Make logo -> Run workflow, then download the 'logo' artifact."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

URL = "https://images-assets.nasa.gov/image/as17-148-22727/as17-148-22727~orig.jpg"
S = 1080
RED = (214, 32, 39)
FONTS = ["/usr/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf",
         "/usr/share/fonts/opentype/montserrat/Montserrat-ExtraBold.otf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def font(size: int) -> ImageFont.FreeTypeFont:
    for f in FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


def earth(src: Image.Image, diameter: int) -> Image.Image:
    """Cut the globe out of the photo (it sits on black space) as RGBA."""
    gray = src.convert("L")
    bbox = gray.point(lambda v: 255 if v > 18 else 0).getbbox()
    g = src.crop(bbox)
    side = max(g.size)
    sq = Image.new("RGB", (side, side), (0, 0, 0))
    sq.paste(g, ((side - g.width) // 2, (side - g.height) // 2))
    sq = sq.resize((diameter, diameter), Image.LANCZOS)
    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((6, 6, diameter * 4 - 6, diameter * 4 - 6), fill=255)
    out = sq.convert("RGBA")
    out.putalpha(mask.resize((diameter, diameter), Image.LANCZOS))
    return out


def space_bg() -> Image.Image:
    """Deep-space background with a soft blue atmospheric glow (no fake stars)."""
    bg = Image.new("RGB", (S, S), (2, 4, 10))
    glow = Image.new("L", (S // 4, S // 4), 0)
    ImageDraw.Draw(glow).ellipse((S // 8 - 105, S // 8 - 105, S // 8 + 105, S // 8 + 105), fill=110)
    glow = glow.filter(ImageFilter.GaussianBlur(18)).resize((S, S), Image.LANCZOS)
    bg.paste((40, 90, 170), (0, 0), glow)
    return bg


def badge(img: Image.Image, text: str, cx: int, y: int, size: int) -> None:
    d = ImageDraw.Draw(img)
    f = font(size)
    l, t, r, b = d.textbbox((0, 0), text, font=f)
    w, h = r - l, b - t
    padx, pady = int(size * 0.35), int(size * 0.22)
    box = (cx - w // 2 - padx, y, cx + w // 2 + padx, y + h + 2 * pady)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle((box[0] + 6, box[1] + 8, box[2] + 6, box[3] + 8), fill=(0, 0, 0, 150))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)))
    d.rectangle(box, fill=RED)
    d.text((cx - w // 2 - l, y + pady - t), text, font=f, fill=(255, 255, 255))


def option_a(src):  # Earth + red "60" news bug at the bottom
    img = space_bg().convert("RGBA")
    e = earth(src, 820)
    img.alpha_composite(e, ((S - 820) // 2, 70))
    badge(img, "60", S // 2, 760, 170)
    return img


def option_b(src):  # Earth + "GLOBE 60" wide broadcast bar
    img = space_bg().convert("RGBA")
    e = earth(src, 860)
    img.alpha_composite(e, ((S - 860) // 2, (S - 860) // 2))
    badge(img, "GLOBE 60", S // 2, 820, 110)
    return img


def option_c(src):  # Earth only, edge to edge, small "60" bug lower right
    img = space_bg().convert("RGBA")
    e = earth(src, 960)
    img.alpha_composite(e, ((S - 960) // 2, (S - 960) // 2))
    badge(img, "60", 790, 800, 120)
    return img


def main(out_dir: str = "logo", src_path: str | None = None) -> None:
    out = Path(out_dir)
    out.mkdir(exist_ok=True)
    if src_path:
        src = Image.open(src_path).convert("RGB")
    else:
        r = requests.get(URL, timeout=120, headers={"User-Agent": "globe60sec-logo/1.0"})
        r.raise_for_status()
        src = Image.open(io.BytesIO(r.content)).convert("RGB")
    src.thumbnail((2400, 2400))
    for name, fn in (("A", option_a), ("B", option_b), ("C", option_c)):
        img = fn(src).convert("RGB")
        img.save(out / f"logo-{name}.png")
        # circle preview, as Instagram shows it
        m = Image.new("L", (S, S), 0)
        ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
        prev = Image.new("RGB", (S, S), (255, 255, 255))
        prev.paste(img, (0, 0), m)
        prev.resize((320, 320), Image.LANCZOS).save(out / f"preview-{name}.png")
    print("Credit: NASA / Apollo 17 crew, 'The Blue Marble' (AS17-148-22727), public domain")


if __name__ == "__main__":
    main(*sys.argv[1:])
