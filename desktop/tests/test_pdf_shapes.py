"""Synthetic crops only. No PDF, network, or OCR model required."""
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
import pdf_shapes as shapes


def cell():
    return Image.new('RGB', (108, 108), 'white')


def render(symbol):
    font = ImageFont.truetype(BytesIO(pymupdf.Font('japan').buffer), 80)
    stamp = Image.new('L', (140, 140))
    ImageDraw.Draw(stamp).text((12, 8), symbol, font=font, fill=255)
    stamp = stamp.crop(stamp.getbbox())
    if symbol in '、。':
        origin = (96 - stamp.width, 10)
    else:
        stamp = stamp.transpose(Image.Transpose.ROTATE_270)
        origin = ((108 - stamp.width) // 2, (108 - stamp.height) // 2)
    image = cell()
    image.paste('black', (*origin, origin[0]+stamp.width, origin[1]+stamp.height), stamp)
    return image


class ShapeTests(unittest.TestCase):
    def test_vertical_symbols_without_hints(self):
        for symbol in '、。「」『』（）【】':
            with self.subTest(symbol=symbol):
                image = render(symbol)
                self.assertEqual(shapes.shape_match(image, True, []), symbol)
                self.assertIsNone(shapes.shape_match(image, False, [symbol]))
                self.assertIsNone(shapes.shape_match(image, True, ['あ']))

    def test_geometry_and_neighbour_fragment(self):
        image = cell()
        draw = ImageDraw.Draw(image)
        draw.ellipse((66, 10, 94, 38), outline='black', width=5)
        draw.rectangle((25, 98, 85, 107), fill='black')
        self.assertEqual(shapes.shape_match(image, True, []), '。')
        self.assertIsNone(shapes.shape_match(image, True, ['、']))
        draw.ellipse((66, 10, 94, 38), fill='black')
        self.assertIsNone(shapes.shape_match(image, True, []))

    def test_ambiguous_strokes_need_hints(self):
        line = cell()
        ImageDraw.Draw(line).rectangle((49, 14, 58, 93), fill='black')
        self.assertIsNone(shapes.shape_match(line, True, []))
        self.assertEqual(shapes.shape_match(line, True, ['ー']), 'ー')
        wave = render('〜')
        self.assertIsNone(shapes.shape_match(wave, True, []))
        self.assertIsNone(shapes.shape_match(wave, True, ['～', '〜']))
        self.assertEqual(shapes.shape_match(wave, True, ['～']), '～')
        self.assertIsNone(shapes.shape_match(wave, True, ['ー']))

    def test_reject_bad_inputs_and_missing_templates(self):
        for image in (cell(), Image.new('RGB', (100, 100)), render('。').resize((16, 16)),
                      render('漢'), render('あ')):
            self.assertIsNone(shapes.shape_match(image, True, []))
        with patch.object(shapes, '_templates', return_value=[]):
            self.assertIsNone(shapes.shape_match(render('。'), True, ['。']))
