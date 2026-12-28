"""Сборка презентации: 20 слайдов, изображения строго по заданным источникам."""
from __future__ import annotations

import argparse
import math
import time
from pathlib import Path
from typing import List

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from slides_data import SLIDES
from wikiimg import Photo, WikiImages

BG = RGBColor(0x15, 0x18, 0x1C)
CARD = RGBColor(0x22, 0x26, 0x2C)
TEXT = RGBColor(0xF2, 0xEF, 0xE9)
MUTED = RGBColor(0xA3, 0xA9, 0xB2)
RED = RGBColor(0xC8, 0x10, 0x2E)
FONT = "Arial"

SW, SH = 13.333, 7.5
M = 0.55
CONTENT_W = SW - 2 * M
CAP_H, GAP = 0.26, 0.14
CONTENT_TOP, CONTENT_BOTTOM = 1.66, 6.72


def new_slide(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = BG
    return slide


def textbox(slide, x, y, w, h, text, size, bold=False, color=TEXT,
            align=PP_ALIGN.LEFT, spacing=1.12):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, line in enumerate(str(text).split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        p.alignment = align
        p.line_spacing = spacing
        for run in p.runs:
            run.font.name = FONT
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = color
    return box


def fit_size(items, w, h, start, minimum=11):
    size = start
    while size > minimum:
        chars = max(10, int(w * 72 / (size * 0.50)))
        lines = sum(max(1, math.ceil(len(t) / chars)) for t in items)
        if lines * size * 1.16 / 72 + len(items) * 0.15 <= h:
            return size
        size -= 1
    return minimum


def bullets(slide, items, x, y, w, h, size=16):
    size = fit_size(items, w, h, size)
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = 1.16
        p.space_after = Pt(10)
        mark = p.add_run()
        mark.text = "■  "
        mark.font.name, mark.font.size, mark.font.bold = FONT, Pt(size - 4), True
        mark.font.color.rgb = RED
        run = p.add_run()
        run.text = item
        run.font.name, run.font.size = FONT, Pt(size)
        run.font.color.rgb = TEXT
    return box


def rect(slide, x, y, w, h, color=RED):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                   Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def header(slide, title):
    rect(slide, M, 0.44, 0.10, 0.60)
    textbox(slide, M + 0.26, 0.40, CONTENT_W - 0.26, 0.9, title, 28, bold=True)


def footer(slide, photos: List[Photo], number: int):
    credits = "; ".join(f"{p.author} — {p.license}" for p in photos if p.origin == "commons")
    text = "Фото: Wikimedia Commons · " + (credits if credits else "см. IMAGES.md")
    if len(text) > 240:
        text = text[:239] + "…"
    textbox(slide, M, 6.94, CONTENT_W - 0.9, 0.45, text, 7, color=MUTED, spacing=1.0)
    textbox(slide, SW - M - 0.8, 6.94, 0.8, 0.3, str(number), 11, bold=True,
            color=MUTED, align=PP_ALIGN.RIGHT)


def place_photo(slide, photo: Photo, x, y, w, h):
    """Фото вписывается ЦЕЛИКОМ, без обрезки, на тёмную подложку."""
    rect(slide, x, y, w, h, CARD)
    inner_w, inner_h = w - 0.12, h - 0.12
    ratio = photo.width / photo.height
    if ratio >= inner_w / inner_h:
        pw, ph = inner_w, inner_w / ratio
    else:
        ph, pw = inner_h, inner_h * ratio
    px, py = x + (w - pw) / 2, y + (h - ph) / 2
    slide.shapes.add_picture(photo.path, Inches(px), Inches(py), Inches(pw), Inches(ph))
    if photo.caption:
        textbox(slide, x, y + h + 0.02, w, CAP_H, photo.caption, 9, color=MUTED)


def photo_grid(slide, photos: List[Photo], x, y, w, h):
    n = len(photos)
    if n == 0:
        return
    cell_h = h - CAP_H
    if n == 1:
        cells = [(x, y, w, cell_h)]
    elif n == 2:
        cw = (w - GAP) / 2
        cells = [(x + i * (cw + GAP), y, cw, cell_h) for i in range(2)]
    elif n == 3:
        cw = (w - 2 * GAP) / 3
        cells = [(x + i * (cw + GAP), y, cw, cell_h) for i in range(3)]
    elif n == 4 and h < 3.6:
        cw = (w - 3 * GAP) / 4
        cells = [(x + i * (cw + GAP), y, cw, cell_h) for i in range(4)]
    else:
        cw, ch = (w - GAP) / 2, (h - 2 * CAP_H - GAP) / 2
        cells = [(x + (i % 2) * (cw + GAP), y + (i // 2) * (ch + CAP_H + GAP), cw, ch)
                 for i in range(min(n, 4))]
    for photo, (cx, cy, cw, ch) in zip(photos, cells):
        place_photo(slide, photo, cx, cy, cw, ch)


def strip_layout(slide, spec, photos):
    header(slide, spec["title"])
    photo_grid(slide, photos, M, CONTENT_TOP, CONTENT_W, 2.95)
    bullets(slide, spec["bullets"], M, 4.90, CONTENT_W, 1.80, size=16)


def split_layout(slide, spec, photos, mirror=False, title_slide=False):
    text_w, photo_w = 4.85, 7.15
    text_x = M if not mirror else SW - M - text_w
    photo_x = SW - M - photo_w if not mirror else M
    if title_slide:
        rect(slide, M, 2.05, 1.30, 0.12)
        textbox(slide, text_x, 2.35, text_w, 2.0, spec["title"], 40, bold=True, spacing=1.02)
        textbox(slide, text_x, 4.35, text_w, 1.0, spec.get("subtitle", ""), 15, color=MUTED)
        bullets(slide, spec["bullets"], text_x, 5.25, text_w, 1.45, size=13)
        photo_grid(slide, photos, photo_x, 1.05, photo_w, 5.55)
    else:
        header(slide, spec["title"])
        bullets(slide, spec["bullets"], text_x, CONTENT_TOP + 0.1, text_w, 4.6, size=16)
        photo_grid(slide, photos, photo_x, CONTENT_TOP, photo_w, CONTENT_BOTTOM - CONTENT_TOP)


def quad_layout(slide, spec, photos):
    header(slide, spec["title"])
    photo_grid(slide, photos, M, CONTENT_TOP, 8.05, CONTENT_BOTTOM - CONTENT_TOP)
    bullets(slide, spec["bullets"], M + 8.30, CONTENT_TOP + 0.05,
            CONTENT_W - 8.30, 4.9, size=14)


def render(slide, spec, photos):
    if not photos:
        header(slide, spec["title"])
        bullets(slide, spec["bullets"], M, CONTENT_TOP, CONTENT_W, 4.5, size=20)
        return
    if spec.get("kind") == "title":
        split_layout(slide, spec, photos, title_slide=True)
        return
    layout = spec.get("layout", "strip")
    if layout == "strip":
        strip_layout(slide, spec, photos)
    elif layout == "quad":
        quad_layout(slide, spec, photos)
    elif layout == "split_r":
        split_layout(slide, spec, photos, mirror=True)
    else:
        split_layout(slide, spec, photos)


def write_report(path: Path, deck, missing):
    lines = ["# Изображения презентации", "",
             "Каждое фото привязано к конкретной статье Википедии (её главное изображение).",
             "Заменить любое фото: положите `images/<ключ>.jpg` — он имеет приоритет.", ""]
    for number, (spec, photos) in enumerate(deck, start=1):
        lines.append(f"## Слайд {number}. {spec['title']}")
        for p in photos:
            lines.append(f"- `{p.key}` — **{p.caption}** · {p.title}  \n"
                         f"  Автор: {p.author} · Лицензия: {p.license} · {p.width}×{p.height}  \n"
                         f"  Источник: {p.page}")
        if not photos:
            lines.append("_Изображения не получены._")
        lines.append("")
    if missing:
        lines += ["## Не найдено — положите свой файл в `images/`", ""]
        lines += [f"- `images/{key}.jpg` — {caption} (слайд «{title}»)"
                  for key, caption, title in missing]
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="out/Zastoi_SSSR_1964_1985.pptx")
    parser.add_argument("--cache", default=".cache")
    parser.add_argument("--images", default="images", help="папка своих фото: <ключ>.jpg")
    parser.add_argument("--max-slides", type=int, default=20)
    parser.add_argument("--time-budget", type=int, default=600)
    parser.add_argument("--check", action="store_true", help="только проверка изображений")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    Path(args.images).mkdir(parents=True, exist_ok=True)
    client = WikiImages(Path(args.cache), Path(args.images),
                        offline=args.offline, refresh=args.refresh)

    specs = SLIDES[:max(10, min(args.max_slides, len(SLIDES)))]
    deadline = time.monotonic() + args.time_budget
    deck, missing = [], []

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(SW), Inches(SH)

    for number, spec in enumerate(specs, start=1):
        print(f"[{number}/{len(specs)}] {spec['title']}", flush=True)
        photos = []
        for photo_spec in spec["photos"]:
            if time.monotonic() > deadline:
                print("    ~ бюджет времени исчерпан", flush=True)
                missing.append((photo_spec["key"], photo_spec["caption"], spec["title"]))
                continue
            photo = client.resolve(photo_spec)
            if photo:
                photos.append(photo)
                print(f"    + {photo.key}: {photo.title} ({photo.width}×{photo.height})",
                      flush=True)
            else:
                missing.append((photo_spec["key"], photo_spec["caption"], spec["title"]))
        deck.append((spec, photos))
        if args.check:
            continue
        try:
            slide = new_slide(prs)
            render(slide, spec, photos)
            footer(slide, photos, number)
            if spec.get("notes"):
                slide.notes_slide.notes_text_frame.text = spec["notes"]
        except Exception as exc:
            print(f"    ! ошибка вёрстки: {exc}", flush=True)

    client.save()
    write_report(out.parent / "IMAGES.md", deck, missing)
    if not args.check:
        prs.save(out)
    total = sum(len(p) for _, p in deck)
    print(f"\nСлайдов: {len(deck)} | изображений: {total} | не найдено: {len(missing)}",
          flush=True)
    for key, caption, title in missing:
        print(f"  нет: {key} — {caption} ({title})", flush=True)
    if not args.check:
        print(f"Файл: {out}", flush=True)
    print(f"Отчёт: {out.parent / 'IMAGES.md'}", flush=True)


if __name__ == "__main__":
    main()
