"""Conservative visual fallback for upright Japanese vertical composition."""
from functools import lru_cache
from io import BytesIO
from math import log
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont


_MARKS = '、。'
_WAVES = '〜～'
_BRACKETS = '「」『』（）【】〈〉《》〔〕［］'
_SYMBOLS = _MARKS + _WAVES + _BRACKETS + 'ー'


def _fonts():
    folder = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for name in ('YuGothB.ttc', 'msgothic.ttc', 'msmincho.ttc'):
        path = folder / name
        if path.is_file():
            try:
                yield ImageFont.truetype(str(path), 96)
            except OSError:
                continue
    try:
        import pymupdf
        yield ImageFont.truetype(BytesIO(pymupdf.Font('japan').buffer), 96)
    except (ImportError, RuntimeError, OSError, ValueError):
        return


def _feature(ink):
    # Independent axis normalization tolerates different type weights. Keep
    # the original aspect ratio as a separate constraint.
    mask = ink.resize((32, 32), Image.Resampling.BOX)
    return log(ink.width / ink.height), mask, sum(mask.tobytes())


@lru_cache(maxsize=1)
def _templates():
    bank = []
    for font in _fonts():
        for char in _SYMBOLS:
            for stroke in (0, 3):
                mask = Image.new('L', (160, 160))
                ImageDraw.Draw(mask).text((24, 8), char, font=font, fill=255,
                                          stroke_width=stroke)
                if not mask.getbbox():
                    continue
                mask = mask.crop(mask.getbbox())
                if char not in _MARKS:
                    mask = mask.transpose(Image.Transpose.ROTATE_270)
                bank.append((char, *_feature(mask)))
                if char in _WAVES:
                    # Fonts differ on the direction of the first lobe.
                    mirrored = mask.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                    bank.append((char, *_feature(mirrored)))
    return bank


def _isolate(image):
    if min(image.size) < 24 or max(image.size) > 2048:
        return None
    grey = image.convert('L')
    if grey.getextrema()[0] > 155:
        return None
    ink = grey.point(lambda v: 255 if v < 170 else 0)
    _, rows = ink.getprojection()
    # A vertical cell can include fragments of adjacent lines of ink. Only
    # discard short edge bands separated from the target by blank rows.
    y = 0
    while y < len(rows):
        if not rows[y]:
            y += 1
            continue
        start = y
        while y < len(rows) and rows[y]:
            y += 1
        if (start == 0 or y == len(rows)) and y - start <= .16 * len(rows):
            ink.paste(0, (0, start, ink.width, y))
    box = ink.getbbox()
    if not box:
        return None
    left, top, right, bottom = box
    if left == 0 or right == ink.width or bottom == ink.height:
        return None
    return ink.crop(box), (left + right) / (2 * ink.width), (top + bottom) / (2 * ink.height)


def shape_match(image: Image.Image, vertical: bool, candidates: list[str]) -> str | None:
    """Match only distinctive vertical symbols. Hints restrict, never force, a match."""
    if not vertical:
        return None
    allowed = set(candidates) if candidates else set(_SYMBOLS)
    if not allowed.intersection(_SYMBOLS):
        return None
    region = _isolate(image)
    if region is None:
        return None
    ink, x, y = region
    w, h = ink.size
    if min(w, h) < 5:
        return None
    if w <= .40 * image.width and h <= .40 * image.height and x > .60 and y < .40:
        family = _MARKS
    elif w >= .30 * image.width and h < .54 * image.height and w > 1.22 * h:
        family = _BRACKETS
    elif h >= .52 * image.height and w < .52 * image.width and h > 1.7 * w and abs(x - .5) < .15:
        # A straight rule and the two wave Unicode variants cannot reliably
        # be disambiguated by pixels alone.
        family = _WAVES + 'ー'
    else:
        return None

    ratio, target, mass = _feature(ink)
    if family == _MARKS:
        # A full stop must have a hollow center. A comma crosses its center.
        center = sum(target.crop((13, 13, 19, 19)).tobytes()) / (36 * 255)
        if .15 < center < .85:
            return None
        if center >= .85:
            # Reject solid dots and reverse diagonals.
            diagonal = sum(target.crop((0, 0, 16, 16)).tobytes())
            diagonal += sum(target.crop((16, 16, 32, 32)).tobytes())
            if diagonal < .70 * mass:
                return None
    elif family == _BRACKETS:
        # A lenticular bracket has one long straight outer edge, unlike
        # parentheses. Retain other bracket families as competing templates.
        flat = max(sum(target.crop((3, y, 29, y+1)).tobytes()) for y in (1, 30))
        family = family.replace('（）' if flat > 23 * 255 else '【】', '')
    scores = {}
    for char, aspect, mask, weight in _templates():
        if char not in family or abs(aspect - ratio) > .70:
            continue
        # Soft Dice overlap penalizes missing strokes even on sparse brackets.
        overlap = sum(ImageChops.darker(target, mask).tobytes())
        total = mass + weight
        score = 2 * overlap / max(1, total) - .12 * abs(aspect - ratio)
        key = '〜' if char in _WAVES else char
        scores[key] = max(scores.get(key, 0), score)
    if not scores:
        return None
    best = max(scores, key=scores.get)
    score = scores.pop(best)
    margin = .055 if score >= .94 else .10
    if score < .74 or score - max(scores.values(), default=0) < margin:
        return None
    if family == _MARKS and (best == '。') != (center <= .15):
        return None
    if best in _WAVES:
        variants = allowed.intersection(_WAVES)
        return next(iter(variants)) if len(variants) == 1 else None
    if best == 'ー' and allowed != {'ー'}:
        return None
    return best if best in allowed else None
