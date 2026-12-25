"""Local glyph repair. The caller serializes all MuPDF access."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

import pymupdf as pdf
from pdf_fonts import FontInfo
from pdf_glyphs import GlyphCache, vote_ocr

_BAD = re.compile(r"\(cid:\d+\)|[\ufffd\x00-\x08\x0b\x0e-\x1f\ue000-\uf8ff\U000f0000-\U0010fffd]")
_KANA = re.compile("[ぁ-ゖァ-ヶ]")


@dataclass
class Glyph:
    char: str
    font: FontInfo | None
    gid: int
    box: tuple
    size: float
    vertical: bool
    index: int = -1

    @property
    def x(self):
        return (self.box[0] + self.box[2]) / 2

    @property
    def y(self):
        return (self.box[1] + self.box[3]) / 2


def _name(name):
    return re.sub(r"^[A-Z]{6}\+", "", name).replace(" ", "")


def _trace(page, fonts):
    refs = defaultdict(set)
    for ref, _, _, name, *_ in page.get_fonts():
        refs[_name(name)].add(ref)
    result = []
    positions = {}
    index = -1
    for span in page.get_texttrace():
        size = span["size"]
        if size <= 0 or span["type"] == 3:
            continue
        ids = refs[_name(span["font"])]
        ref = next(iter(ids)) if len(ids) == 1 else None
        if ref and ref not in fonts:
            try:
                data = page.parent.extract_font(ref)[3]
                fonts[ref] = FontInfo(data) if data else None
            except Exception:
                fonts[ref] = None
        for code, gid, origin, box in span["chars"]:
            char = chr(code) if 0 < code <= 0x10ffff else "�"
            if char == "�" or unicodedata.category(char).startswith("C"):
                char = ""
            if not char.isspace():
                index += 1
            glyph = Glyph(char, fonts.get(ref), gid, box, size, bool(span["wmode"]), index)
            # Color layers and fill/stroke passes share an origin. Ligature
            # continuation records (gid -1) must retain their own text.
            owner = getattr(glyph.font, "color_base", None)
            base = owner(gid) if owner else None
            pos = (span["font"], base or gid, round(size, 2), *(round(v, 1) for v in origin))
            if gid >= 0 and pos in positions:
                old = result[positions[pos]]
                if not old.char and char:
                    result[positions[pos]] = glyph
                if not old.char or old.char == char:
                    continue
            if gid >= 0:
                positions[pos] = len(result)
            result.append(glyph)
    return result


def _layout(glyphs, height):
    if not glyphs:
        return False, []
    # A short final page can have more running furniture than body text.
    interior = [g for g in glyphs if .085*height < g.y < .94*height]
    size = Counter(round(g.size, 1) for g in (interior or glyphs)).most_common(1)[0][0]
    body = [g for g in glyphs if abs(g.size - size) <= size * .12]
    # Upright Japanese is often emitted as separate horizontal text objects.
    down = sum(abs(a.x-b.x) < .4*size and .45*size < b.y-a.y < 1.7*size
               for a, b in zip(body, body[1:]))
    vertical = down >= max(3, len(body)*.35) or sum(g.vertical for g in body) > len(body)/2
    if vertical:
        # Only exclude small marginal text outside the main writing area.
        top = min(height * .085, min(g.y for g in body) - .55*size)
        bottom = max(height * .94, max(g.y for g in body) + .55*size)
        def keep(g):
            if g.size >= size*.88:
                return True
            if g.y >= height*.95 and g.char.isdecimal():
                return False
            return top <= g.y <= bottom

        items = sorted((g for g in glyphs if keep(g)),
                       key=lambda g: -g.x)
        groups = []
        for g in items:
            if not groups or groups[-1][0].x - g.x > size*.55:
                groups.append([])
            groups[-1].append(g)
        # Equal-height marks retain PDF paint order, not the x order used
        # for detecting columns.
        rows = [sorted(group, key=lambda g: (g.y, g.index)) for group in groups]
    else:
        rows = []
        for g in glyphs:
            if not rows or abs(rows[-1][-1].y-g.y) > .55*g.size or g.x < rows[-1][-1].x-g.size:
                rows.append([])
            rows[-1].append(g)
    lines = []
    for row in rows:
        line = []
        for g in row:
            if line:
                prev = line[-1]
                gap = g.y-prev.y if vertical else g.x-prev.x
                # Distributed ruby can occupy one full body cell per kana.
                spacing = 2.1 if vertical and max(g.size, prev.size) < .68*size else 1.8
                if gap > spacing*max(g.size, prev.size):
                    lines.append(line)
                    line = []
            line.append(g)
        if line:
            lines.append(line)
    return vertical, lines


def _mask_cids(page, glyphs, original):
    """Only mask a parser character when it reproduces MuPDF's CID fallback."""
    if not original or not any(not g.char for g in glyphs):
        return original
    strict = page.get_text("text", flags=pdf.TEXTFLAGS_TEXT & ~pdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE)
    if "�" not in strict:
        return original
    default = page.get_text("text", flags=pdf.TEXTFLAGS_TEXT)
    if len(default) != len(strict):
        return original
    # Include whitespace CIDs in the exact parser match.
    if original == default:
        return strict
    positions = [i for i, c in enumerate(original) if not c.isspace()]
    pairs = [(a, b) for a, b in zip(default, strict) if not b.isspace()]
    if len(positions) != len(pairs):
        return original
    if any(b != "�" and original[i] not in (b, "�") for i, (_, b) in zip(positions, pairs)):
        return original
    out = list(original)
    aligned = all(g.index < len(pairs) and (not g.char or g.char == pairs[g.index][1])
                  for g in glyphs if not g.char.isspace())
    for i, (a, b) in zip(positions, pairs):
        if b == "�" and original[i] == a:
            out[i] = "�"
    if aligned:
        for g in glyphs:
            if not g.char and pairs[g.index][1] == "�":
                c = out[positions[g.index]]
                if not _BAD.fullmatch(c):
                    g.char = c
    return "".join(out)


def _crop(page, rect, scale_limit=6):
    from PIL import Image
    rect = rect * page.rotation_matrix & page.rect
    if rect.is_empty:
        return None
    scale = min(scale_limit, 768/max(rect.width, rect.height))
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=rect, colorspace=pdf.csRGB)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _shape(doc, layouts, occurrences):
    number, row, i = occurrences[0]
    g = row[i]
    if not layouts[number][0] or not g.font or not g.font.is_vertical(g.gid):
        return None
    choices = g.font.candidates(g.gid)
    if any(c != "ー" and unicodedata.category(c)[0] not in "PS" for c in choices):
        return None
    from pdf_shapes import shape_match
    image = _crop(doc[number], pdf.Rect(g.box), 8)
    if image is not None:
        return shape_match(image, True, choices)


def _samples(doc, occurrences):
    seen = set()
    for number, line, i in occurrences:
        lo = hi = i
        while lo > max(0, i-2) and line[lo-1].char.strip() and not _BAD.search(line[lo-1].char):
            lo -= 1
        while hi < min(len(line)-1, i+2) and line[hi+1].char.strip() and not _BAD.search(line[hi+1].char):
            hi += 1
        for start, end in ((lo, hi), (i, i), (lo, i), (i, hi)):
            prefix = "".join(g.char for g in line[start:i])
            suffix = "".join(g.char for g in line[i+1:end+1])
            if (prefix, suffix) in seen:
                continue
            seen.add((prefix, suffix))
            page = doc[number]
            rect = pdf.Rect(line[i].box)
            for g in line[start:end+1]:
                rect |= pdf.Rect(g.box)
            pad = .08 * line[i].size
            image = _crop(page, rect + (-pad, -pad, pad, pad))
            if image is None:
                continue
            yield image, prefix, suffix
            if len(seen) >= 6:
                return


def _ruby(lines):
    """Attach only well-aligned right-side readings, leaving source glyphs intact."""
    readings, attached = {}, set()
    for n, row in enumerate(lines):
        reading = "".join(g.char or "�" for g in row)
        if not re.fullmatch("[ぁ-ゖー]+", reading):
            continue
        first, last = row[0], row[-1]
        size = first.size
        if any(abs(g.size-size) > .12*size for g in row):
            continue
        center = (first.y + last.y) / 2
        for base in lines[n+1:]:
            em = base[0].size
            if not .35*em <= size <= .68*em or not .62*em <= first.x-base[0].x <= 1.22*em:
                continue
            span = [g for g in base if first.y-.5*size <= g.y <= last.y+.5*size]
            if not span or abs((span[0].y+span[-1].y)/2-center) > .32*em:
                continue
            # A reading may cover a kanji stem together with its okurigana.
            if not re.fullmatch("[一-鿿々]+[ぁ-ゖ]*", "".join(g.char or "�" for g in span)):
                continue
            if id(span[-1]) not in readings:
                readings[id(span[-1])] = "(" + reading + ")"
                attached.add(n)
            break
    return readings, attached


def _merge(original, lines, vertical):
    readings, attached = _ruby(lines) if vertical else ({}, set())
    recovered = "\n".join(
        "".join((g.char or "�") + readings.get(id(g), "") for g in row).strip()
        for n, row in enumerate(lines) if n not in attached
    ).strip()
    if not recovered.replace("�", "").strip():
        recovered = ""
    cleaned = _BAD.sub("�", original)
    if not recovered:
        return cleaned if cleaned.replace("�", "").strip() else ""
    if not vertical and cleaned.strip():
        # Preserve parser spacing and every known character when aligned.
        src = [i for i, c in enumerate(cleaned) if not c.isspace()]
        # A single missing parser cell can expand to a kana and combining mark.
        dst = [g.char or "�" for row in lines for g in row if not g.char.isspace()]
        if len(src) == len(dst) and all(cleaned[i] in ("�", c) or c == "�"
                                        for i, c in zip(src, dst)):
            out = list(cleaned)
            for i, c in zip(src, dst):
                if out[i] == "�":
                    out[i] = c
            return "".join(out)
        if len(src) == len(dst):
            # A second parser may have decoded a subset of missing glyphs.
            return cleaned
        if cleaned.replace("�", "").strip():
            return cleaned
    return recovered


class RepairSession:
    def __init__(self, cache_dir: Path | None = None):
        self.cache = GlyphCache(cache_dir)
        self._work = defaultdict(set)
        self._blocked = set()

    def _resolve(self, font, gid):
        local = font.lookup_text(gid)
        if local:
            return local
        signature = font.signature(gid)
        if not signature or signature in self._blocked:
            return None
        votes = self._work.get((font.family.casefold(), signature), set())
        cached = self.cache.lookup(signature)
        evidence = votes | {cached} if cached else votes
        if len(evidence) != 1:
            return None
        candidate = next(iter(evidence))
        choices = font.candidates(gid)
        return candidate if not choices or candidate in choices else None

    def _collect(self, doc, learn_only=False, *, reference=False):
        fonts, pages, learned = {}, [], set()
        for page in doc:
            try:
                glyphs = _trace(page, fonts)
            except Exception:
                glyphs = []
            for g in glyphs:
                if not g.font or g.gid <= 0 or g.char.isspace() or (not reference and not g.char):
                    continue
                item = (g.font, g.gid, g.char)
                if item not in learned:
                    learned.add(item)
                    signature = g.font.signature(g.gid)
                    if signature and g.char:
                        local = g.font.lookup_text(g.gid)
                        if local and local != g.char:
                            self._blocked.add(signature)
                            continue
                        cached = self.cache.lookup(signature)
                        if cached and cached != g.char:
                            # Only corroborated native evidence can retire a
                            # previous mapping permanently (SQLite scalar 0).
                            if local == g.char:
                                self.cache.learn(signature, g.char)
                            self._blocked.add(signature)
                            continue
                        if signature in self._blocked:
                            continue
                        if not cached:
                            self.cache.learn(signature, g.char)
                    if reference and signature and g.font.family:
                        # Never feed inferred text back to GlyphCache. Keep every
                        # conflicting vote, even when one source is more frequent.
                        evidence = self._work[g.font.family.casefold(), signature]
                        if g.char:
                            evidence.add(g.char)
                        strict = g.font.work_lookup(g.gid)
                        if strict:
                            evidence.add(strict)
            if not learn_only:
                pages.append(glyphs)
        return pages

    def prime(self, paths: list[Path]):
        paths = list(dict.fromkeys(paths))
        self._work.clear()
        self._blocked.clear()
        for path in paths:
            try:
                with pdf.open(str(path)) as doc:
                    self._collect(doc, learn_only=True, reference=True)
            except Exception:
                continue
        self.cache.flush()

    def repair(self, path: Path, pages: list[str], ocr_factory) -> tuple[list[str], dict]:
        try:
            try:
                doc = pdf.open(str(path))
            except Exception:
                if pages:
                    return list(pages), {}
                raise
            with doc:
                if doc.needs_pass and pages:
                    return list(pages), {}
                return self._repair(doc, pages, ocr_factory)
        finally:
            self.cache.flush()

    def _repair(self, doc, pages, ocr_factory):
        if pages and len(pages) != len(doc):
            return list(pages), {}
        traces = self._collect(doc)
        output = list(pages) if pages else [""] * len(doc)
        layouts, pending = {}, defaultdict(list)
        resolved = {}
        for number, glyphs in enumerate(traces):
            page = doc[number]
            try:
                output[number] = _mask_cids(page, glyphs, output[number])
            except Exception:
                pass
            original = output[number]
            vertical, lines = _layout(glyphs, page.cropbox.height)
            if not vertical and original.strip() and not _BAD.search(original):
                continue
            layouts[number] = (vertical, lines)
            for row in lines:
                for i, g in enumerate(row):
                    if g.char:
                        continue
                    key = (g.font, g.gid) if g.font and g.gid > 0 else id(g)
                    if key not in resolved:
                        char = None
                        if g.font and g.gid > 0:
                            char = self._resolve(g.font, g.gid)
                        resolved[key] = char or ""
                    g.char = resolved[key]
                    if not g.char:
                        pending[key].append((number, row, i))

        hints = {}
        codes = iter(range(0xe000, 0xf900))
        # One original-orientation crop per unresolved font/gid, before OCR
        # initialization so a successful shape pass needs no reader.
        for key, occurrences in list(pending.items()):
            try:
                char = _shape(doc, layouts, occurrences)
            except Exception:
                continue
            if char:
                for _, line, idx in occurrences:
                    line[idx].char = char
                del pending[key]
        reader = ocr_factory() if pending and ocr_factory else None
        for occurrences in pending.values():
            _, row, i = occurrences[0]
            g = row[i]
            char = None
            if reader is not None:
                try:
                    char = vote_ocr(reader, list(_samples(doc, occurrences)))
                except Exception:
                    pass
            if not char and g.font and g.gid > 0:
                choices = list(dict.fromkeys(g.font.candidates(g.gid)))
                if len(choices) >= 2 and all(_KANA.fullmatch(c) for c in choices):
                    marker = next(codes, None)
                    if marker is not None:
                        char = chr(marker)
                        hints[char] = choices
            if char:
                for _, line, idx in occurrences:
                    line[idx].char = char
        for number, (vertical, lines) in layouts.items():
            output[number] = _merge(output[number], lines, vertical)
        used = set("".join(output))
        return output, {k: v for k, v in hints.items() if k in used}
