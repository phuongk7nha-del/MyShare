"""Chụp ảnh theo tọa độ màn hình (đã nhân DPI) và trích xuất văn bản giữ cấu trúc đoạn."""

import asyncio
import mss
from PIL import Image, ImageOps
import winocr
from winrt.windows.media.ocr import OcrEngine

_LANGS = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
_OCR_LANG = next((l for l in _LANGS if l.lower().startswith("en")), _LANGS[0] if _LANGS else "")


def _extract_paragraphs(res) -> str:
    items: list[tuple[str, float, float, float, float, float]] = []
    for line in res.lines:
        txt = " ".join((line.text or "").split())
        if not txt:
            continue
        words = list(line.words)
        if words:
            top = min(w.bounding_rect.y for w in words)
            bot = max(w.bounding_rect.y + w.bounding_rect.height for w in words)
            left = min(w.bounding_rect.x for w in words)
            right = max(w.bounding_rect.x + w.bounding_rect.width for w in words)
        else:
            top = bot = left = right = 0.0
        items.append((txt, top, bot, max(1.0, bot - top), left, right))

    if not items:
        return ""

    avg_h = sum(it[3] for it in items) / len(items)
    min_left = min(it[4] for it in items)
    max_width = max((it[5] - it[4]) for it in items) or 1.0

    paragraphs: list[str] = [items[0][0]]
    for prev, curr in zip(items, items[1:]):
        prev_txt, _, prev_bot, _, prev_left, prev_right = prev
        curr_txt, curr_top, _, _, curr_left, _ = curr

        v_gap = curr_top - prev_bot
        prev_w = prev_right - prev_left
        is_bullet = curr_txt.startswith(("•", "- ", "* ", "– ", "— ")) or (
            len(curr_txt) > 2 and curr_txt[0].isdigit() and curr_txt[1] in ".)"
        )
        prev_ended_short = prev_w < 0.72 * max_width and prev_txt.endswith(
            (".", "!", "?", ":", "”", '"')
        )
        is_indented = (curr_left - min_left) > 1.8 * avg_h

        if v_gap > 0.65 * avg_h or is_bullet or prev_ended_short or is_indented:
            paragraphs.append(curr_txt)
        elif paragraphs[-1].endswith("-") and curr_txt[:1].islower():
            paragraphs[-1] = paragraphs[-1][:-1] + curr_txt
        else:
            paragraphs[-1] = f"{paragraphs[-1]} {curr_txt}"

    return "\n\n".join(paragraphs)


def capture_and_ocr(rect: tuple[int, int, int, int], dpr: float = 1.0) -> str:
    try:
        x, y, w, h = (int(v) for v in rect)
    except (TypeError, ValueError):
        return ""

    if w < 5 or h < 5 or not _OCR_LANG:
        return ""

    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

        # Upscale & pad tight snips so WinOCR does not miss edge characters
        if img.height < 40 or img.width < 80:
            img = img.resize((img.width * 2, img.height * 2), Image.Resampling.BICUBIC)
        img = ImageOps.expand(img, border=12, fill=img.getpixel((0, 0)))

        res = asyncio.run(winocr.to_coroutine(winocr.recognize_pil(img, _OCR_LANG)))
        return _extract_paragraphs(res)
    except Exception as exc:
        print(f"[WARN] OCR failed: {exc}", flush=True)
        return ""
