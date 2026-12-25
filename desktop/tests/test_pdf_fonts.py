import sys
import unittest
from io import BytesIO
from pathlib import Path

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.colorLib.builder import buildCOLR
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from pdf_fonts import FontInfo, _vertical_blocks


def fixture(chars, features="", family="ABCDEF+Example", shapes=None, x=0, layers=None,
            count=7):
    fb = FontBuilder(1000, isTTF=True)
    names = [".notdef"] + [f"item{i}" for i in range(1, count + 1)]
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): names[i] for c, i in chars.items()})
    glyphs = {}
    for i, name in enumerate(names):
        pen = TTGlyphPen(None)
        y, size = (shapes or {}).get(i, (i * 10, 100))
        if i and i != 7:
            pen.moveTo((x, y))
            pen.lineTo((x + size, y))
            pen.lineTo((x, y + size))
            pen.closePath()
        glyphs[name] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (1000, 0) for n in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    if layers:
        fb.font["COLR"] = buildCOLR(layers, version=0)
    if features:
        addOpenTypeFeaturesFromString(fb.font, features)
    out = BytesIO()
    fb.save(out)
    return FontInfo(out.getvalue())


class FontTests(unittest.TestCase):
    def test_work_evidence(self):
        group = [1, 2, *range(8, 18), 28]
        def make(offsets, known):
            rules = " ".join(f"sub item{v+1} by item{v+100};" for v in offsets)
            return fixture({c: i + 1 for c, i in known.items()}, "feature vert { " + rules + " } vert;", count=250)
        weak = make(group, {"々": 5})
        self.assertEqual(weak.lookup(1 + 100), "、")
        self.assertIsNone(weak.work_lookup(101))
        offsets = group + [64 + ord(c) - ord("ぁ") for c in "ぁぃぅぇぉっゃゅょ"]
        strong = make(offsets, {"々": 5, "あ": 65, "い": 67, "う": 69, "え": 71})
        self.assertEqual(strong.work_lookup(101), "、")
        self.assertIsNone(strong.work_lookup(1))
        self.assertEqual(strong.signature(101), weak.signature(101))

    def test_combining_kana(self):
        rules = " ".join(f"sub item{i} by item{i+25};" for i in (3, 4, 9, 11, 13, 15, 17))
        features = ("feature vert { " + rules + " } vert; "
                    "feature ccmp { sub item10 item1 by item23; "
                    "sub item12 item1 by item21; } ccmp;")
        f = fixture({"ア": 10, "イ": 12}, features, count=45)
        self.assertIsNone(f.lookup(23))
        self.assertEqual(f.lookup_text(23), "ア\u3099")
        self.assertIsNone(f.work_lookup(23))
        self.assertIsNone(fixture({"ア": 10}, features, count=45).lookup_text(23))

    def test_quote_run(self):
        group = set(range(10, 26)) | {31, 32}
        known = {32: {"…"}}
        self.assertEqual(_vertical_blocks(known, {80: group})[22], {"“"})
        self.assertFalse(_vertical_blocks(known, {80: group | {28}}))

    def test_shifted_punctuation(self):
        for origin in (7, 200):
            known = {origin + 5: {"々"}}
            group = {origin + n for n in (1, 2, *range(8, 18), 28)}
            result = _vertical_blocks(known, {500: group})
            self.assertEqual(result[origin + 1], {"、"})
            self.assertEqual(result[origin + 14], {"『"})
            self.assertEqual(result[origin + 28], {"〜"})
            self.assertFalse(_vertical_blocks({}, {500: group}))
            self.assertFalse(_vertical_blocks(known, {500: group - {origin + 9}}))
            known[origin + 2] = {"※"}
            self.assertFalse(_vertical_blocks(known, {500: group}))

    def test_wide_and_kana(self):
        def run(text, anchors, start):
            def gid(c):
                return 50 + ord(c) - ord(start)
            known = {gid(c): {c} for c in anchors}
            result = _vertical_blocks(known, {999: {gid(c) for c in text}})
            return {c for c in text if result.get(gid(c)) == {c}}

        self.assertIn("ー", run("ァィゥェォッャュョー", "アイウエ", "ァ"))
        self.assertFalse(run("ァィゥェォッャュョー", "ア", "ァ"))
        self.assertIn("゛", run("゛゜ァィゥェォ", "アイ", "ァ"))
        self.assertIn("（", run("（），．：［］～", "ＡＢ", "！"))
        self.assertFalse(run("（），．：［］～", "Ａ", "！"))

    def test_layer_ownership(self):
        f = fixture({"★": 1, "☆": 2}, layers={
            "item1": [("item3", 0), ("item4", 1)],
            "item2": [("item4", 1), ("item5", 2)],
        })
        self.assertEqual(f.color_base(3), 1)
        self.assertEqual(f.lookup(3), "★")
        self.assertEqual(f.lookup(5), "☆")
        self.assertIsNone(f.color_base(4))
        self.assertIsNone(f.lookup(4))
        self.assertEqual(set(f.candidates(4)), {"★", "☆"})

    def test_vertical(self):
        f = fixture({"。": 1, "︑": 2}, """
            feature vert { sub item1 by item4; } vert;
            feature vrt2 { sub item2 by item5; } vrt2;
        """)
        self.assertEqual(f.family, "Example")
        self.assertFalse(f.is_vertical(1))
        self.assertFalse(f.is_vertical(2))
        self.assertTrue(f.is_vertical(4))
        self.assertTrue(f.is_vertical(5))
        self.assertEqual(f.lookup(4), "。")
        self.assertEqual(f.lookup(5), "、")

    def test_collision(self):
        f = fixture({"「": 1, "『": 2}, """
            feature vert { sub item1 by item4; sub item2 by item4; } vert;
        """)
        self.assertIsNone(f.lookup(4))
        self.assertTrue(f.is_vertical(4))
        self.assertIsNone(f.work_lookup(4))
        self.assertEqual(set(f.candidates(4)), {"「", "『"})
        self.assertIsNone(fixture({"一": 1, "二": 1}).lookup(1))

    def test_interpolation(self):
        f = fixture({"あ": 1, "い": 3}, "feature vert { sub item2 by item6; } vert;")
        self.assertEqual(f.lookup(6), "ぃ")
        for chars in ({"あ": 1}, {"あ": 1, "う": 3}, {"ア": 1, "い": 3}):
            f = fixture(chars)
            self.assertIsNone(f.lookup(2))
            self.assertTrue(f.candidates(2))

    def test_cross_subset_signature(self):
        f = fixture({})
        ref = fixture({"。": 4}, shapes={4: (20, 100)})
        self.assertEqual(f.signature(2), ref.signature(4))
        self.assertNotEqual(f.signature(1), ref.signature(4))
        self.assertNotEqual(f.signature(2), fixture({}, x=25).signature(2))
        self.assertNotEqual(f.signature(2), fixture({}, shapes={2: (20, 90)}).signature(2))
        self.assertIsNone(f.signature(7))
        self.assertIsNone(f.lookup(2))

    def test_invalid(self):
        for f in (FontInfo(b"broken"), fixture({})):
            for gid in (-1, 0, 999):
                self.assertFalse(f.is_vertical(gid))
                self.assertIsNone(f.signature(gid))
                self.assertIsNone(f.lookup(gid))
                self.assertEqual(f.candidates(gid), [])


if __name__ == "__main__":
    unittest.main()

