"""Pinned CPU models, shared Japanese line detector and per-user downloads."""
import hashlib
import threading
import urllib.request
from functools import lru_cache
from typing import NamedTuple


class Asset(NamedTuple):
    url: str
    size: int
    sha256: str

    @property
    def name(self):
        return self.url.rsplit('/', 1)[1]


NDL = 'https://raw.githubusercontent.com/ndl-lab/ndlocr-lite/2.0.0/src/'
MANGA = 'https://huggingface.co/misterantibully/manabu-manga-ocr-int8/resolve/6b928914ad13726d61bb81b3aca87d7d88f7fd58/'
DETECTOR = Asset(NDL + 'model/deim-s-1024x1024-261124.onnx', 40280965,
                 'f9a41c8453dd687f370bee199fd6d47ecf583cc14f1d839a0b416db39b356e8c')
READERS = (
    Asset(NDL + 'model/parseq-ndl-24x256-30-tiny-499epoch-261124.onnx', 36738502,
          '063ec5b3201bce79d56c3ad73b5726cf76ec6a82f42e11a89466ae683755296c'),
    Asset(NDL + 'model/parseq-ndl-24x384-50-tiny-278epoch-261124.onnx', 37808553,
          'd3dd9e7733aeff5c9f50687c7da6e8d01915a0bf07cfbefe1d9ac58241c61471'),
    Asset(NDL + 'model/parseq-ndl-24x768-100-tiny-153epoch-261124.onnx', 42588187,
          '06462b0dbd5b0b8508545c8c3d485cf20dbf4ffa652fe145e69c9e7457080602'),
)
CHARSET = Asset(NDL + 'config/NDLmoji.yaml', 42434,
                'f6ad5a2de444b495155866af811cf1a98309dcae3225db802767ea531a2dc529')
ENCODER = Asset(MANGA + 'encoder_model.onnx', 88814145,
                '7d8cac082d740bc85e904409caab2a7423b428b67c81fdb6ebbe1b7bec2ee777')
DECODER = Asset(MANGA + 'decoder_model.onnx', 44989760,
                'b17ea64e6575c7c9ebe3dc14e50cd3014adce627375c662c1ea1c6a1ee95f52e')
VOCAB = Asset(MANGA + 'vocab.txt', 24072,
              '344fbb6b8bf18c57839e924e2c9365434697e0227fac00b88bb4899b78aa594d')
MODELS = {'ndl': (DETECTOR, CHARSET, *READERS), 'manga': (DETECTOR, VOCAB, ENCODER, DECODER)}


@lru_cache(maxsize=32)
def _checksum(path, modified):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class ModelStore:
    def __init__(self, root):
        self.root = root
        self.operation = threading.Lock()
        self.progress = None

    def valid(self, asset):
        path = self.root / asset.name
        try:
            stat = path.stat()
            return stat.st_size == asset.size and _checksum(path, stat.st_mtime_ns) == asset.sha256
        except OSError:
            return False

    def ready(self, model):
        return all(self.valid(asset) for asset in MODELS[model])

    def status(self):
        models = {}
        for key, assets in MODELS.items():
            missing = sum(asset.size for asset in assets if not self.valid(asset))
            partial = any((self.root / asset.name).exists() or self.temp(asset).exists()
                          for asset in assets[1:])
            if not partial and (self.root / DETECTOR.name).exists():
                partial = not any((self.root / a.name).exists()
                                  for group in MODELS.values() for a in group[1:])
            models[key] = dict(ready=not missing, partial=partial, missing=missing)
        return dict(models=models, progress=self.progress)

    def temp(self, asset):
        return self.root / (asset.name + '.part')

    def download(self, model):
        if not self.operation.acquire(blocking=False):
            raise ValueError('OCR 正在使用或更新，请稍后再试')
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            missing = [a for a in MODELS[model] if not self.valid(a)]
            total = sum(a.size for a in missing)
            done = 0
            self.progress = dict(model=model, done=done, total=total)
            for asset in missing:
                def report(count):
                    self.progress = dict(model=model, done=done + count, total=total)
                self.fetch(asset, report)
                done += asset.size
        finally:
            self.progress = None
            self.operation.release()

    def fetch(self, asset, report):
        temp = self.temp(asset)
        try:
            checksum = hashlib.sha256()
            with urllib.request.urlopen(asset.url, timeout=90) as response, temp.open('wb') as out:
                while chunk := response.read(256 * 1024):
                    if out.tell() + len(chunk) > asset.size:
                        raise ValueError('模型文件过大')
                    out.write(chunk)
                    checksum.update(chunk)
                    report(out.tell())
                if out.tell() != asset.size or checksum.hexdigest() != asset.sha256:
                    raise ValueError('模型完整性校验失败')
            temp.replace(self.root / asset.name)
        except (OSError, ValueError) as exc:
            raise ValueError(f'下载 {asset.name} 失败，请重试。{exc}') from exc
        finally:
            temp.unlink(missing_ok=True)

    def remove(self, model):
        if not self.operation.acquire(blocking=False):
            raise ValueError('OCR 正在使用或更新，请稍后再试')
        try:
            other = 'manga' if model == 'ndl' else 'ndl'
            keep_detector = any((self.root / a.name).exists() for a in MODELS[other][1:])
            for asset in reversed(MODELS[model]):
                if asset != DETECTOR or not keep_detector:
                    (self.root / asset.name).unlink(missing_ok=True)
                self.temp(asset).unlink(missing_ok=True)
        finally:
            self.operation.release()
