"""Synthetic PDFs only. No OCR models or external files required."""
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import pymupdf as pdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import pdf_repair as repair
import prepare_script


class RepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "document.pdf"
        self.session = repair.RepairSession()
        self.off = Mock(return_value=None)

    def make_pdf(self, text="語", broken=True, pages=1):
        with pdf.open() as doc:
            for i in range(pages):
                page = doc.new_page()
                page.insert_font(fontname="F", fontbuffer=pdf.Font("japan").buffer)
                page.insert_text((60, 120), text, fontname="F")
            if broken:
                doc.xref_set_key(page.get_fonts()[0][0], "ToUnicode", "null")
            doc.save(self.path)
        with pdf.open(self.path) as doc:
            return [page.get_text() for page in doc]

    def test_horizontal_cid_and_correct_alternate(self):
        original = self.make_pdf()
        self.assertNotEqual(original[0].strip(), "語")
        self.assertNotIn("�", original[0])
        self.assertEqual(self.session.repair(self.path, original, self.off), (["語\n"], {}))
        alternate = ["  文 \n"]
        self.assertEqual(self.session.repair(self.path, alternate, self.off), (alternate, {}))
        self.off.assert_not_called()

    def test_bad_pdf_preserves_parser_result(self):
        self.path.write_bytes(b"not a PDF")
        self.assertEqual(self.session.repair(self.path, ["原文"], self.off), (["原文"], {}))

    def test_prime_deduplicates_references_and_does_not_learn_predictions(self):
        original = self.make_pdf()
        with patch.object(repair, "_trace", wraps=repair._trace) as trace, \
                patch.object(self.session.cache, "learn") as learn:
            self.session.prime([self.path, self.path])
            self.assertEqual(trace.call_count, 1)
            self.assertEqual(self.session.repair(self.path, original, self.off)[0], ["語\n"])
            learn.assert_not_called()

    def test_prime_reference_cache(self):
        self.make_pdf(broken=False)
        reference = self.path.rename(self.root / "reference.pdf")
        original = self.make_pdf()
        self.session.prime([reference])
        with patch.object(repair.FontInfo, "lookup", return_value=None):
            self.assertEqual(self.session.repair(self.path, original, self.off)[0], ["語\n"])
        self.off.assert_not_called()

    def test_vertical_layers_and_small_body(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((300, 20), "01", fontsize=7)
            for x, text in [(200, "EFGH"), (300, "ABCD")]:
                for i, ch in enumerate(text):
                    page.insert_text((x, 150+i*14), ch, fontsize=14)
            page.insert_text((300, 206), "X", fontsize=9)
            page.insert_text((300, 206), "X", fontsize=9, render_mode=1)
            doc.save(self.path)
        self.assertEqual(self.session.repair(self.path, [], self.off), (["ABCDX\nEFGH"], {}))

    def test_scan(self):
        with pdf.open() as doc:
            doc.new_page()
            doc.save(self.path)
        self.assertEqual(self.session.repair(self.path, [], self.off), ([""], {}))
        self.off.assert_not_called()

    def test_short_final_page_and_numeric_footer(self):
        def glyph(c, x, y, size):
            return repair.Glyph(c, None, 0, (x, y, x, y), size, False)
        header = [glyph("題", x, 16, 10) for x in range(10, 90, 10)]
        body = [glyph(c, 100, 420+i*14, 14) for i, c in enumerate("最後の本文1")]
        footer = [glyph("2", 60, 498, 10)]
        vertical, lines = repair._layout(header + body + footer, 520)
        self.assertTrue(vertical)
        self.assertEqual(repair._merge("", lines, vertical), "最後の本文1")

    def test_one_missing_cell_can_expand_without_displacing_neighbors(self):
        original = self.make_pdf("日語本")
        with patch.object(repair.FontInfo, "lookup_text", return_value="か\u309a"):
            result, hints = self.session.repair(self.path, ["日�本"], self.off)
            self.assertEqual(result, ["日か\u309a本"])
            self.assertFalse(hints)
        self.off.assert_not_called()

    def test_vertical_reading_attaches_only_on_right_of_kanji(self):
        def glyph(c, x, y, size):
            return repair.Glyph(c, None, 0, (x, y, x, y), size, False)
        base = [glyph(c, 100, y, 14) for c, y in zip("空白と", (50, 64, 78))]
        small = [glyph(c, 113, 46.5+i*7, 7) for i, c in enumerate("くうはく")]
        result = repair._merge("", [small, base], True)
        self.assertEqual(result, "空白(くうはく)と")
        self.assertEqual(prepare_script.transform(result, re.compile("(?!)"))[0], "空白と")
        self.assertEqual(repair._merge("", [base, small], True), "空白と\nくうはく")
        self.assertEqual("".join(g.char for g in base), "空白と")

    def test_work_evidence_is_temporary_strict_and_unanimous(self):
        original = self.make_pdf()
        other = self.root / "other.pdf"
        other.write_bytes(self.path.read_bytes())
        with patch.object(repair.FontInfo, "work_lookup", return_value="語") as strict, \
                patch.object(repair.FontInfo, "lookup_text", return_value=None), \
                patch.object(repair.FontInfo, "candidates", return_value=[]), \
                patch.object(self.session.cache, "learn") as learn:
            self.session.prime([other])
            strict.return_value = None
            self.assertEqual(self.session.repair(self.path, original, self.off)[0], ["語\n"])
            strict.side_effect = ["語", "文"]
            self.session.prime([other, self.path])
            self.assertEqual(self.session.repair(self.path, original, self.off)[0], [""])
            strict.side_effect = None
            self.session.prime([])
            self.assertFalse(self.session._work)
            learn.assert_not_called()

    def test_inferred_text_never_overwrites_conflicting_persistent_mapping(self):
        original = self.make_pdf()
        cache = self.root / "fonts"
        session = repair.RepairSession(cache)
        session.cache.learn("outline", "文")
        session.cache.flush()
        with patch.object(repair.FontInfo, "signature", return_value="outline"), \
                patch.object(session.cache, "learn") as learn:
            session.prime([self.path])
            self.assertEqual(session.repair(self.path, original, self.off)[0], ["語\n"])
            learn.assert_not_called()
        check = repair.GlyphCache(cache)
        self.assertEqual(check.lookup("outline"), "文")
        check.flush()

    def test_two_native_files_permanently_retire_conflict_across_restarts(self):
        cache = self.root / "fonts"
        self.make_pdf("文", broken=False)
        first = self.path.rename(self.root / "first.pdf")
        native = self.make_pdf("語", broken=False)
        # Force two genuine native mappings to share one outline key.
        with patch.object(repair.FontInfo, "signature", return_value="same-outline"):
            repair.RepairSession(cache).prime([first])
            second = repair.RepairSession(cache)
            self.assertEqual(second.cache.lookup("same-outline"), "文")
            second.prime([first, self.path])
            self.assertEqual(second.repair(self.path, native, self.off)[0], native)
            restarted = repair.RepairSession(cache)
            self.assertIsNone(restarted.cache.lookup("same-outline"))
            restarted.prime([first])
            check = repair.RepairSession(cache)
            self.assertIsNone(check.cache.lookup("same-outline"))
            check.cache.flush()

    def test_reject_incompatible_cache_and_weak_work_evidence(self):
        original = self.make_pdf()
        with patch.object(repair.FontInfo, "work_lookup", return_value=None), \
                patch.object(repair.FontInfo, "signature", return_value="outline"):
            self.session.prime([self.path])
            self.assertFalse(any(self.session._work.values()))
            self.session.cache.learn("outline", "文")
            with patch.object(repair.FontInfo, "lookup_text", return_value=None), \
                    patch.object(repair.FontInfo, "candidates", return_value=["語"]):
                self.assertEqual(self.session.repair(self.path, original, self.off)[0], [""])

    def test_native_conflict_with_font_is_not_exported(self):
        original = self.make_pdf(broken=False)
        with patch.object(repair.FontInfo, "lookup_text", return_value="文"), \
                patch.object(self.session.cache, "learn") as learn:
            self.session.prime([self.path])
            self.assertEqual(self.session.repair(self.path, original, self.off)[0], original)
            learn.assert_not_called()
            self.assertFalse(any(self.session._work.values()))

    def test_shape_requires_vertical_substitution_and_precedes_ocr(self):
        self.make_pdf()
        with pdf.open(self.path) as doc:
            font = Mock()
            font.is_vertical.return_value = False
            font.candidates.return_value = []
            font.lookup.return_value = None
            font.lookup_text.return_value = None
            font.signature.return_value = None
            row = [repair.Glyph("", font, 8, (50, y, 64, y+14), 14, True)
                   for y in (100, 114, 128, 142)]
            with patch("pdf_shapes.shape_match", return_value="。") as shape:
                self.assertIsNone(repair._shape(doc, {0: (True, [])}, [(0, row, 0)]))
                font.is_vertical.return_value = True
                self.assertIsNone(repair._shape(doc, {0: (False, [])}, [(0, row, 0)]))
                font.candidates.return_value = ["語"]
                self.assertIsNone(repair._shape(doc, {0: (True, [])}, [(0, row, 0)]))
                shape.assert_not_called()
                font.candidates.return_value = []
                with patch.object(self.session, "_collect", return_value=[row]):
                    self.assertEqual(self.session._repair(doc, [], self.off), (["。。。。"], {}))
                shape.assert_called_once()
                self.assertEqual(shape.call_args.args[0].mode, "RGB")
                self.off.assert_not_called()

    def test_entirely_unknown_goes_back_to_scan(self):
        original = self.make_pdf()
        with patch.object(repair.FontInfo, "lookup", return_value=None), \
                patch.object(repair.FontInfo, "candidates", return_value=["あ"]):
            self.assertEqual(self.session.repair(self.path, original, self.off), ([""], {}))

    def test_later_page_teaches_earlier_page(self):
        self.make_pdf(pages=2)
        trace = repair._trace

        def later_native(page, fonts):
            result = trace(page, fonts)
            if page.number == 1:
                result[0].char = "語"
            return result

        with patch.object(repair, "_trace", later_native), \
                patch.object(repair.FontInfo, "lookup", return_value=None):
            self.assertEqual(self.session.repair(self.path, [], self.off), (["語", "語"], {}))
        self.off.assert_not_called()

    def test_color_passes_use_one_owner(self):
        font = Mock()
        font.color_base.return_value = 42
        page = Mock()
        page.get_fonts.return_value = [(1, "", "", "Color")]
        page.get_texttrace.return_value = [
            dict(font="Color", size=12, type=0, wmode=0,
                 chars=[(65533, gid, (30, 45), (30, 33, 42, 45))])
            for gid in [5, 5, 6, 7, 7]]
        self.assertEqual(len(repair._trace(page, {1: font})), 1)

    def test_uncertain_candidates_and_ocr(self):
        self.make_pdf("日語本", pages=2)
        source = ["日�本"] * 2
        with patch.object(repair.FontInfo, "lookup", return_value=None), \
                patch.object(repair.FontInfo, "candidates") as candidates:
            for choices in ([], ["あ"], ["。"], ["あ", "。"], ["ア", "ヷ"]):
                candidates.return_value = choices
                self.assertEqual(self.session.repair(self.path, source, self.off), (source, {}))
            candidates.return_value = ["い", "あ"]
            pages, hints = self.session.repair(self.path, source, self.off)
            self.assertEqual(len(hints), 1)
            marker = next(iter(hints))
            self.assertEqual(hints[marker], candidates.return_value)
            self.assertEqual(pages, ["日"+marker+"本"] * 2)
            factory = Mock()
            with patch.object(repair, "vote_ocr", return_value="語") as vote:
                self.assertEqual(self.session.repair(self.path, source, factory), (["日語本"] * 2, {}))
                factory.assert_called_once()
                vote.assert_called_once()
                samples = vote.call_args.args[1]
                self.assertIn(("日", "本"), [(a, b) for _, a, b in samples])
                self.assertTrue(all(im.width and im.height for im, _, _ in samples))
