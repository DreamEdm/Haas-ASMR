import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
from pdf_glyphs import GlyphCache, vote_ocr


class CacheTests(unittest.TestCase):
    def test_independent_writers_and_permanent_conflict(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'cache'
            a, b = GlyphCache(root), GlyphCache(root)
            signature = 'synthetic/path/to/font'
            a.learn(signature, '木')
            a.learn('shared', '川')
            b.learn('shared', '山')
            b.learn('other', '𠮷')
            self.assertEqual(b.lookup('shared'), '山')
            a.flush()
            self.assertIsNone(b.lookup('shared'))
            b.flush()
            c = GlyphCache(root)
            c.learn('shared', '川')
            c.flush()
            self.assertIsNone(c.lookup('shared'))
            self.assertEqual(c.lookup(signature), '木')
            self.assertEqual(c.lookup('other'), '𠮷')
            c.flush()
            for path in root.iterdir():
                data = path.read_bytes()
                self.assertNotIn(signature.encode(), data)
                self.assertNotIn('木'.encode(), data)

    def test_memory_only(self):
        cache = GlyphCache(None)
        for char in ('', 'ab', ' ', '\ufffd', '\ue001', '\x00', '\u0301', '□'):
            cache.learn('invalid', char)
            self.assertIsNone(cache.lookup('invalid'))
        cache.learn('a', 'あ')
        cache.flush()
        self.assertEqual(cache.lookup('a'), 'あ')
        cache.learn('a', 'い')
        cache.learn('a', 'あ')
        self.assertIsNone(cache.lookup('a'))

    def test_unavailable_cache_retries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'blocked'
            root.touch()
            cache = GlyphCache(root)
            cache.learn('x', '字')
            cache.flush()
            self.assertIsNone(cache.lookup('x'))
            root.unlink()
            cache.flush()
            self.assertEqual(cache.lookup('x'), '字')
            cache.flush()


class VoteTests(unittest.TestCase):
    def vote(self, *rows):
        reader = Mock()
        reader.recognize.side_effect = [answer for _, _, answer in rows]
        samples = [(Image.new('L', (12, 12)), left, right) for left, right, _ in rows]
        result = vote_ocr(reader, samples)
        for call in reader.recognize.call_args_list:
            self.assertEqual(call.args[0].mode, 'RGB')
            self.assertEqual(call.args[1], 3)
        return result

    def test_distinct_contexts(self):
        single = ('', '', '木')
        pair = ('大', '', '大木')
        self.assertIsNone(self.vote(single, single))
        self.assertIsNone(self.vote(pair, pair))
        self.assertEqual(self.vote(single, pair), '木')
        self.assertEqual(self.vote(('大', 'の', '大木の'), ('', '々', '木々')), '木')
        self.assertIsNone(self.vote(single, pair, ('大', '', '大山')))

    def test_abstentions(self):
        self.assertIsNone(self.vote(('', '', '木'), ('大', '', '小木'),
                                    ('', '々', '木山'), ('大', '', '大木木')))
        self.assertIsNone(self.vote(('', '', '�'), ('大', '', '大�')))
        self.assertEqual(self.vote(('', '', RuntimeError()), ('大', '', '大木'),
                                   ('', '々', '木々')), '木')
