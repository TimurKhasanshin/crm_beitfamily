"""
images.py — обработка изображений объектов (Pillow).

Две операции:
  compress_image(data)  — сжать при загрузке: авто-ориентация по EXIF, ресайз
                          до 1920px по большей стороне, JPEG качество 82.
  watermark_image(data) — наложить водяной знак при выгрузке на сайт:
                          диагональный полупрозрачный текст, не мешающий просмотру.

Водяной знак накладывается ТОЛЬКО на копию, уходящую на сайт; в CRM хранится
чистое сжатое фото.
"""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont, ImageOps

MAX_SIDE = 1920
JPEG_QUALITY = 82
WATERMARK_TEXT = "beitfamily.co.il"


def _load_rgb(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)        # учесть ориентацию с телефона
    return im.convert("RGB")


def compress_image(data: bytes, max_side: int = MAX_SIDE, quality: int = JPEG_QUALITY) -> bytes:
    """Сжать изображение для хранения: ресайз + JPEG. Возвращает байты JPEG."""
    im = _load_rgb(data)
    w, h = im.size
    if max(w, h) > max_side:
        if w >= h:
            im = im.resize((max_side, round(h * max_side / w)), Image.LANCZOS)
        else:
            im = im.resize((round(w * max_side / h), max_side), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def _font(size: int) -> ImageFont.ImageFont:
    # Pillow >= 10.1: load_default(size) даёт масштабируемый шрифт без внешних файлов.
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        try:
            return ImageFont.truetype("DejaVuSans.ttf", size)
        except Exception:
            return ImageFont.load_default()


def watermark_image(data: bytes, text: str = WATERMARK_TEXT, quality: int = 88) -> bytes:
    """Диагональный полупрозрачный водяной знак (не мешает просмотру)."""
    base = _load_rgb(data).convert("RGBA")
    w, h = base.size
    diag = int((w ** 2 + h ** 2) ** 0.5) + 2
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    font = _font(max(16, w // 26))
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    gap_x = tw + max(60, tw // 2)
    gap_y = th * 5

    y = 0
    row = 0
    while y < diag:
        x = -(row % 2) * (gap_x // 2)   # шахматный сдвиг рядов
        while x < diag:
            draw.text((x + 1, y + 1), text, font=font, fill=(0, 0, 0, 34))   # мягкая тень
            draw.text((x, y), text, font=font, fill=(255, 255, 255, 52))     # ~20% непрозрачности
            x += gap_x
        y += gap_y
        row += 1

    layer = layer.rotate(30, resample=Image.BICUBIC)
    left, top = (diag - w) // 2, (diag - h) // 2
    layer = layer.crop((left, top, left + w, top + h))

    out = Image.alpha_composite(base, layer).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()
