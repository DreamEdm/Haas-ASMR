"""Offline CPU recognition of script pages. Imported only for OCR requests."""
import json

import numpy as np
import onnxruntime as ort
import pymupdf
from PIL import Image

from ocr_models import CHARSET, DECODER, DETECTOR, ENCODER, READERS, VOCAB


def tensor(image, size):
    resized = image.resize(size, Image.Resampling.BILINEAR)
    pixels = np.asarray(resized, dtype=np.float32) / 127.5 - 1
    return np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])


class Reader:
    def __init__(self, root, model):
        self.root = root
        self.sessions = {}
        if model == 'ndl':
            lines = (root / CHARSET.name).read_text('utf8').splitlines()
            # The pinned NDL YAML stores its alphabet as a JSON-quoted scalar.
            charset = next(line for line in lines if line.strip().startswith('charset_train:'))
            self.chars = json.loads(charset.split(':', 1)[1])
            self.recognize = self.ndl
        else:
            self.chars = (root / VOCAB.name).read_text('utf8').splitlines()
            self.recognize = self.manga

    def session(self, asset):
        if asset not in self.sessions:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            self.sessions[asset] = ort.InferenceSession(
                str(self.root / asset.name), opts, providers=['CPUExecutionProvider'])
        return self.sessions[asset]

    def lines(self, image):
        detector = self.session(DETECTOR)
        size = detector.get_inputs()[0].shape[-1]
        edge = max(image.size)
        square = Image.new('RGB', (edge, edge))
        square.paste(image)
        pixels = np.asarray(square.resize((size, size)), dtype=np.float32) / 255
        pixels -= [0.485, 0.456, 0.406]
        pixels /= [0.229, 0.224, 0.225]
        labels, boxes, scores, counts = detector.run(None, {
            'images': np.ascontiguousarray(pixels.transpose(2, 0, 1)[None]),
            'orig_target_sizes': np.array([[size, size]], dtype=np.int64),
        })
        rows = []
        for i in np.argsort(-scores[0]):
            # NDL labels are one-based. Ignore blocks, page numbers and ruby.
            if scores[0, i] < 0.25 or labels[0, i] not in (2, 3, 5, 6, 17):
                continue
            x, y, right, bottom = np.rint(boxes[0, i] * edge / size).astype(int).tolist()
            x, y = max(x, 0), max(y, 0)
            right, bottom = min(right, image.width), min(bottom, image.height)
            if right - x < 3 or bottom - y < 3:
                continue
            area = (right - x) * (bottom - y)
            for (a, b, c, d), _ in rows:
                overlap = max(0, min(right, c) - max(x, a)) * max(0, min(bottom, d) - max(y, b))
                if overlap > 0.85 * min(area, (c - a) * (d - b)):
                    break
            else:
                rows.append(((x, y, right, bottom), int(counts[0, i])))
        vertical = sum((d - b) - (c - a) for (a, b, c, d), _ in rows) > 0
        if vertical:
            return sorted(rows, key=lambda row: (-row[0][2], row[0][1]))
        return sorted(rows, key=lambda row: (row[0][1], row[0][0]))

    def ndl(self, image, count):
        if image.height > image.width:
            image = image.transpose(Image.Transpose.ROTATE_90)
        # The detector's length classes select 30, 50 or 100 characters.
        first = {3: 0, 2: 1}.get(count, 2)
        for asset in READERS[first:]:
            session = self.session(asset)
            _, _, height, width = session.get_inputs()[0].shape
            logits = session.run(None, {'images': tensor(image, (width, height))})[0]
            ids = logits[0].argmax(axis=1).tolist()
            if 0 in ids:
                return ''.join(self.chars[i - 1] for i in ids[:ids.index(0)]).strip()
        raise ValueError('NDL 识别行过长，请检查分行')

    def manga(self, image, count):
        pixels = tensor(image.convert('L').convert('RGB'), (224, 224))
        hidden = self.session(ENCODER).run(None, {'pixel_values': pixels})[0]
        decoder = self.session(DECODER)
        tokens = [2]
        for _ in range(128):
            logits = decoder.run(None, {'input_ids': np.array([tokens], dtype=np.int64),
                                        'encoder_hidden_states': hidden})[0]
            token = int(logits[0, -1].argmax())
            if token == 3:
                return ''.join(self.chars[i].removeprefix('##') for i in tokens[1:] if i > 4)
            tokens.append(token)
        raise ValueError('Manga OCR 识别行过长，请检查分行')

    def page(self, page):
        scale = min(150 / 72, 3000 / max(page.rect.width, page.rect.height))
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        image = Image.frombytes('RGB', (pixmap.width, pixmap.height), pixmap.samples)
        lines = [self.recognize(image.crop(box), count) for box, count in self.lines(image)]
        return '\n'.join(line for line in lines if line)
