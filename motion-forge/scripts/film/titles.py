"""Text overlays using installed system fonts. No fonts are bundled."""
from functools import lru_cache
from pathlib import Path
import os

from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=80)
def system_font(kind, pixels):
    if kind == "ui":
        names = ("seguisb.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf")
    elif kind == "mono":
        names = ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc", "cour.ttf")
    else:
        return ImageFont.truetype(kind, pixels)
    for name in names:
        for location in (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name, name):
            try:
                return ImageFont.truetype(str(location), pixels)
            except OSError:
                continue
    return ImageFont.load_default(size=pixels)


def title_card(take, number, count, size, contacts, custom_font=None):
    scale = 2
    image = Image.new("RGBA", (1920 * scale, 1080 * scale))
    draw = ImageDraw.Draw(image)
    dark, muted, accent = "#14242C", "#354C57", "#F46337"

    def text(x, y, value, kind, pixels, fill=dark, tracking=0., align="left"):
        font = system_font(kind, round(pixels * scale))
        step = tracking * scale
        width = font.getlength(value) + max(0, len(value) - 1) * step
        x = x * scale - (width if align == "right" else 0)
        if not tracking:
            draw.text((x, y * scale), value, fill=fill, font=font, anchor="ls")
            return
        for i, char in enumerate(value):
            px = x + font.getlength(value[:i + 1]) - font.getlength(char) + step * i
            draw.text((round(px), round(y * scale)), char, fill=fill, font=font, anchor="ls")

    for i in range(3):
        corners = [(0, 26), (9, 2), (16, 2), (7, 26)]
        draw.polygon([((84 + (i*10 + x)*1.25)*scale, (65 + y*1.25)*scale)
                      for x, y in corners], fill=accent)
    text(143, 96, "Motion Forge", "ui", 39, tracking=-1.24)
    number_text = f"{number:02d}/{count:02d}"
    text(1835, 92, number_text, "mono", min(23., 119./len(number_text)), muted, .8, align="right")

    # Custom labels shrink before wrapping. Keep the unshortened title in the
    # chapter metadata and never use a clip label as part of a file name.
    title = take.title[:120]
    family = str(custom_font) if custom_font else "ui"
    base_tracking = -.033 if title.isascii() and custom_font is None else 0.
    font = system_font(family, 69 * scale)
    width = font.getlength(title) / scale + max(0, len(title) - 1) * base_tracking * 69
    px = max(31, min(69, int(69 * 532 / max(width, 1.))))
    font = system_font(family, px * scale)
    step = base_tracking * px

    def fits(value):
        return font.getlength(value) / scale + max(0, len(value) - 1) * step <= 535

    if fits(title):
        text(81, 931, title, family, px, tracking=step)
    else:
        split = max((i for i in range(1, len(title)) if fits(title[:i])), default=1)
        boundary = title.rfind(" ", 0, split + 1)
        if boundary >= split * .5:
            split = boundary
        first, second = title[:split].strip(), title[split:].strip()
        if not fits(second) or take.title != title:
            while second and not fits(second + "…"):
                second = second[:-1]
            second += "…"
        text(81, 931 - round(px * 1.25), first, family, px, tracking=step)
        text(81, 931, second, family, px, tracking=step)
    text(86, 984, take.caption, "mono", 25, muted, .45)
    if contacts:
        text(1835, 887, "BODENKONTAKT", "mono", 21, muted, 1.72, align="right")
        text(1556, 941, "Links", "ui", 22, dark, -.1, align="right")
        text(1556, 975, "Rechts", "ui", 22, dark, -.1, align="right")
    return image.resize(size, Image.Resampling.LANCZOS)


def detail_card(take, number, count, size, custom_font=None):
    """Reserve the bottom strip for a close-up's caption and leave fingers clear."""
    scale = 2
    image = Image.new("RGBA", (1920*scale, 1080*scale))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 1000*scale, 1920*scale, 1080*scale), fill="#111D24")
    for i in range(3):
        corners = [(0, 26), (9, 2), (16, 2), (7, 26)]
        draw.polygon([((54+10*i+x)*scale, (1026+y)*scale) for x, y in corners], fill="#FF754C")
    title = take.title[:120]
    family = str(custom_font) if custom_font else "ui"
    pixels = 33*scale
    font = system_font(family, pixels)
    if font.getlength(title) > 1020*scale:
        font = system_font(family, max(17*scale, int(pixels*1020*scale/font.getlength(title))))
        if font.getlength(title) > 1020*scale:
            while title and font.getlength(title+"…") > 1020*scale:
                title = title[:-1]
            title += "…"
    draw.text((112*scale, 1052*scale), title, font=font, fill="#F2F7F9", anchor="ls")
    caption = f"{take.caption}      {number:02d}/{count:02d}"
    font = system_font("mono", 26*scale)
    draw.text((1866*scale, 1050*scale), caption, font=font, fill="#B6C7CF", anchor="rs")
    return image.resize(size, Image.Resampling.LANCZOS)
