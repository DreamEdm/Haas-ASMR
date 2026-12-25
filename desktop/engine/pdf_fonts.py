"""Local, per-font evidence for PDF glyph recovery. Never log document data."""
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from struct import unpack_from
import unicodedata as ud

from fontTools import agl
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont


def _char(value):
    if len(value) != 1 or ud.category(value).startswith("C") or value.isspace():
        return None
    parts = ud.decomposition(value).split()
    if len(parts) == 2 and parts[0] == "<vertical>":
        return chr(int(parts[1], 16))
    return value


def _kana(code):
    for start, end in ((0x3041, 0x3096), (0x30A1, 0x30FA)):
        if start <= code <= end:
            return start
    return None


def _vertical_blocks(chars, sources):
    """Fit Unicode runs to GSUB input coverage, never to output glyph order."""
    inputs = set().union(*sources.values())
    if not inputs:
        return {}
    known = {g: ord(next(iter(v))) for g, v in chars.items() if len(v) == 1}
    proposals = defaultdict(set)

    def fit(start, end, anchors, required, forbidden, recover, minimum):
        offsets = defaultdict(int)
        for g, u in known.items():
            if u in anchors:
                offsets[g - u] += 1
        for delta, count in offsets.items():
            if count < minimum or delta + start <= 0:
                continue
            if any(delta + u not in inputs for u in required):
                continue
            if any(delta + u in inputs for u in forbidden):
                continue
            if any(delta + u in chars and chars[delta + u] != {chr(u)}
                   for u in range(start, end + 1)):
                continue
            for u in recover:
                if delta + u in inputs:
                    proposals[delta + u].add(chr(u))

    # Unicode vertical presentation forms identify the bracket pairs.
    vertical = {ord(_char(chr(u))) for u in range(0xFE10, 0xFE49)
                if ud.decomposition(chr(u)).startswith("<vertical>")}
    brackets = set(range(0x3008, 0x3012)) & vertical
    cjk = {0x3001, 0x3002, 0x301C} | brackets
    fit(0x3000, 0x301F, range(0x3000, 0x3020), cjk,
        {0x3003, 0x3005, 0x3012}, cjk | {0x3014, 0x3015}, 1)
    # Dashes through quotation marks, then the two ellipses after a gap.
    fit(0x2010, 0x2026, range(0x2010, 0x2027),
        set(range(0x2010, 0x2020)) | {0x2025, 0x2026},
        range(0x2020, 0x2025), {0x201C, 0x201D}, 1)
    # Width variants of ASCII parentheses, comma, period, colon and brackets.
    wide = {ord(c) for c in "（），．：［］～"}
    fit(0xFF01, 0xFF5E, range(0xFF01, 0xFF5F), wide,
        {0xFF07, 0xFF0A, 0xFF11, 0xFF21}, wide, 2)
    small = {ord(c) for c in "ぁぃぅぇぉっゃゅょ"}
    for shift in (0, 0x60):
        start = 0x3041 + shift
        pattern = {u + shift for u in small}
        recover = pattern | {ord(c) + shift for c in "ゎゕゖ"}
        if shift:
            recover.add(0x30FC)
        fit(start, start + (0x5B if shift else 0x55), range(start, start + 0x56), pattern,
            {start + i for i in (1, 3, 5, 7, 9)}, recover, 4)
    # U+3097/98 are unassigned. Align spacing voice marks backwards from
    # katakana, requiring both marks and the following small-vowel pattern.
    marks = {0x309B, 0x309C}
    fit(0x3099, 0x30AA, range(0x30A1, 0x30AB),
        marks | set(range(0x30A1, 0x30AA, 2)), {0x309D, 0x309E}, marks, 2)
    return proposals


def _color_layers(font):
    # Both COLR v0 and v1 have the same legacy base/layer record header.
    # Avoid expanding the entire v1 paint graph for a subset PDF.
    data = font.getTableData("COLR")
    version, count, base, layers, size = unpack_from(">HHIIH", data)
    if version > 1 or base + count * 6 > len(data) or layers + size * 4 > len(data):
        return {}
    owners = defaultdict(set)
    budget = 4 * size
    for i in range(count):
        gid, first, length = unpack_from(">HHH", data, base + i * 6)
        budget -= length
        if budget < 0 or first + length > size:
            return {}
        for j in range(first, first + length):
            layer, = unpack_from(">H", data, layers + j * 4)
            owners[layer].add(gid)
    return owners


class FontInfo:
    def __init__(self, data: bytes):
        self.family = ""
        self._names = ()
        self._chars = defaultdict(set)
        self._sources = defaultdict(set)
        self._inferred = {}
        self._compositions = defaultdict(set)
        self._layers = {}
        self._symbols = {}
        self._cache = {}
        self._signatures = {}
        self._glyphs = None
        try:
            font = TTFont(BytesIO(data), lazy=True, fontNumber=0)
            order = font.getGlyphOrder()
            ids = dict(zip(order, range(len(order))))
            if len(ids) != len(order):
                return
            self._font = font
            self._names = order
        except Exception:
            return
        try:
            name = font["name"].getBestFamilyName() or ""
            self.family = re.sub(r"^[A-Z]{6}\+", "", name).strip()
        except Exception:
            pass
        try:
            for table in font["cmap"].tables:
                if not table.isUnicode():
                    continue
                for code, name in table.cmap.items():
                    char = _char(chr(code))
                    if char and ids.get(name):
                        self._chars[ids[name]].add(char)
        except Exception:
            self._chars.clear()
        try:
            gsub = font["GSUB"].table
            indices = {i for f in gsub.FeatureList.FeatureRecord
                       if f.FeatureTag in ("vert", "vrt2")
                       for i in f.Feature.LookupListIndex}
            for i in indices:
                lookup = gsub.LookupList.Lookup[i]
                for sub in lookup.SubTable:
                    sub = getattr(sub, "ExtSubTable", sub)
                    for src, dst in getattr(sub, "mapping", {}).items():
                        if isinstance(dst, list) and len(dst) == 1:
                            dst = dst[0]
                        if isinstance(dst, str) and ids.get(src) and ids.get(dst) and src != dst:
                            self._sources[ids[dst]].add(ids[src])
        except Exception:
            self._sources.clear()
        self._inferred = _vertical_blocks(self._chars, self._sources)
        if self._inferred:
            try:
                self._read_compositions(gsub, ids)
            except Exception:
                self._compositions.clear()
        if "COLR" in font:
            try:
                self._layers = _color_layers(font)
                self._symbols = self._system_symbols()
            except Exception:
                pass

    def _read_compositions(self, gsub, ids):
        # The combining pair immediately precedes the spacing marks in the
        # anchored U+3099..U+30AA run. Require repeated ccmp use on kana.
        marks = {}
        for gid, values in self._inferred.items():
            if values == {"゛"} and self._inferred.get(gid + 1) == {"゜"}:
                marks[gid - 2] = "\u3099"
                marks[gid - 1] = "\u309a"
        if not marks:
            return
        indices = {i for f in gsub.FeatureList.FeatureRecord if f.FeatureTag == "ccmp"
                   for i in f.Feature.LookupListIndex}
        bases = defaultdict(set)
        for i in indices:
            for sub in gsub.LookupList.Lookup[i].SubTable:
                sub = getattr(sub, "ExtSubTable", sub)
                for name, rules in getattr(sub, "ligatures", {}).items():
                    for rule in rules:
                        parts = (ids[name], *(ids[c] for c in rule.Component))
                        self._compositions[ids[rule.LigGlyph]].add(parts)
                        if len(parts) == 2 and parts[1] in marks:
                            bases[parts[1]].add(parts[0])
        self._combining = {g: marks[g] for g, group in bases.items()
                           if sum(any(_kana(ord(c)) for c in self._chars.get(b, ()))
                                  for b in group) >= 2}

    def lookup_text(self, gid: int) -> str | None:
        """Like lookup, also allowing a verified kana + combining mark."""
        char = self.lookup(gid)
        rules = self._compositions.get(gid)
        if char or not rules or len(rules) != 1 or self.candidates(gid):
            return char
        parts = next(iter(rules))
        if len(parts) != 2 or parts[1] not in self._combining:
            return None
        base = self.lookup(parts[0])
        if base and _kana(ord(base)):
            return ud.normalize("NFC", base + self._combining[parts[1]])
        return None

    def is_vertical(self, gid: int) -> bool:
        """True for a vert/vrt2 output glyph, even if its text is ambiguous."""
        return bool(self._sources.get(gid))

    def work_lookup(self, gid: int) -> str | None:
        """Export local evidence only, for a per-work (family, signature) vote."""
        sources = self._sources.get(gid)
        if not sources or len(sources) != 1 or not self.family:
            return None
        source = next(iter(sources))
        options, sure = self._resolve(gid)
        if not sure or source in self._sources:
            return None
        char = options[0]
        if self._chars.get(source) == {char}:
            return char
        if self._inferred.get(source) != {char}:
            return None
        if 0x3000 <= ord(char) <= 0x303F:
            # Some subsets retain just one punctuation anchor. Require the
            # adjacent independently fitted hiragana block as corroboration.
            start = source - ord(char) + 0x3000
            if not any(self._inferred.get(start + off) == {"ぁ"}
                       for off in (0x40, 0x41)):
                return None
        elif ord(char) < 0x3000:
            return None
        return char

    def _system_symbols(self):
        root = os.environ.get("WINDIR")
        if not root or self.family.casefold() != "segoe ui emoji" or not self._layers:
            return {}
        font = self._font
        with TTFont(Path(root) / "Fonts" / "seguiemj.ttf", lazy=True) as ref:
            if (ref["name"].getBestFamilyName() != self.family
                    or ref["head"].fontRevision != font["head"].fontRevision
                    or len(ref.getGlyphOrder()) != len(self._names)
                    or ref["name"].getDebugName(5) != font["name"].getDebugName(5)
                    or ref.getTableData("COLR") != font.getTableData("COLR")):
                return {}
            cmap = ref.getBestCmap()
            if any(ref.getGlyphID(cmap[ord(c)]) != g
                   for g, values in self._chars.items() for c in values):
                return {}
            symbols = defaultdict(set)
            for code, name in cmap.items():
                if ud.category(chr(code)).startswith("S"):
                    symbols[ref.getGlyphID(name)].add(chr(code))
            return symbols

    def color_base(self, gid: int) -> int | None:
        """Unique COLR owner for grouping co-located layer records upstream."""
        owners = self._layers.get(gid)
        if owners and len(owners) == 1:
            return next(iter(owners))
        return None

    def _local(self, gid):
        direct = self._chars.get(gid, set())
        if direct:
            return set(direct), len(direct) == 1
        if gid in self._layers:
            colors = set()
            for owner in self._layers[gid]:
                colors.update(self._chars.get(owner, ()))
                colors.update(self._symbols.get(owner, ()))
            return colors, len(colors) == 1 and self.color_base(gid) is not None
        if gid in self._symbols:
            return set(self._symbols[gid]), len(self._symbols[gid]) == 1
        name = self._names[gid]
        # AGL strips arbitrary suffixes, including ligature/variant names.
        base = re.sub(r"\.(vert|vrt2)$", "", name)
        if "." not in base and "_" not in base and len(base) < 64:
            try:
                char = _char(agl.toUnicode(base))
            except (ValueError, OverflowError):
                char = None
            if char:
                values = {char}.union(self._inferred.get(gid, ()))
                return values, len(values) == 1
        if gid in self._inferred:
            return set(self._inferred[gid]), len(self._inferred[gid]) == 1

        hints = set()
        anchors = []
        for direction in (-1, 1):
            for step in range(1, 9):
                offset = direction * step
                values = self._chars.get(gid + offset)
                if not values:
                    continue
                if len(values) == 1:
                    code = ord(next(iter(values)))
                    guess = code - offset
                    if _kana(code) and _kana(code) == _kana(guess):
                        anchors.append(guess)
                        hints.add(chr(guess))
                    elif (code >> 8) == (guess >> 8) in (0x30, 0xFF):
                        if ud.category(chr(guess)).startswith("P") or guess in (0x301C, 0x30FC, 0xFF5E):
                            hints.add(chr(guess))
                break
        return hints, len(anchors) == 2 and anchors[0] == anchors[1]

    def _resolve(self, gid, path=()):
        if not 0 < gid < len(self._names) or gid in path or len(path) >= 12:
            return (), False
        if gid in self._cache:
            return self._cache[gid]
        choices, sure = self._local(gid)
        sources = self._sources.get(gid)
        if sources:
            if not sure and gid not in self._chars:
                choices.clear()
            sure = True
            for source in sources:
                options, reliable = self._resolve(source, path + (gid,))
                choices.update(options)
                sure &= reliable
        result = sorted(choices), sure and len(choices) == 1
        self._cache[gid] = result
        return result

    def lookup(self, gid: int) -> str | None:
        options, sure = self._resolve(gid)
        return options[0] if sure else None

    def candidates(self, gid: int) -> list[str]:
        return list(self._resolve(gid)[0])

    def signature(self, gid: int) -> str | None:
        """Hash decomposed paths in em coordinates, keeping the original origin."""
        if not 0 < gid < len(self._names):
            return None
        if gid not in self._signatures:
            try:
                if self._glyphs is None:
                    self._glyphs = self._font.getGlyphSet()
                pen = DecomposingRecordingPen(self._glyphs, skipMissingComponents=False)
                glyph = self._glyphs[self._names[gid]]
                if "glyf" in self._font:
                    # Avoid fontTools moving xMin to the horizontal side bearing.
                    with self._glyphs.pushDepth():
                        glyph.draw(pen)
                else:
                    glyph.draw(pen)
                scale = 65536 / self._font["head"].unitsPerEm
                digest = sha256()
                drawn = False
                for op, points in pen.value:
                    drawn |= op in ("lineTo", "curveTo", "qCurveTo")
                    coords = tuple(None if pt is None else tuple(round(v * scale) for v in pt)
                                   for pt in points)
                    digest.update(repr((op, coords)).encode("ascii"))
                self._signatures[gid] = digest.hexdigest() if drawn else None
            except Exception:
                self._signatures[gid] = None
        return self._signatures[gid]

