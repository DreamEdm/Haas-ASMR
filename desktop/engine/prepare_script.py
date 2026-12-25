"""Local TXT and PDF extraction and dialogue cleanup."""
import re
import threading
from contextlib import ExitStack

DEFAULT_PDF_ENGINE = 'pymupdf'
PDF_ENGINES = (DEFAULT_PDF_ENGINE, 'pypdf', 'pdfplumber')
# PyMuPDF documents must not be used concurrently from different scan threads.
pdf_lock = threading.Lock()

def read_txt(p, encoding):
    data = p.read_bytes()
    if encoding:
        return data.decode(encoding, errors="strict"), encoding
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16"
    try:
        return data.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        return data.decode("cp932", errors="strict"), "cp932"


def pdf_pages(p, engine):
    if engine == "pypdf":
        from pypdf import PdfReader
        with p.open("rb") as f:
            doc = PdfReader(f)
            if doc.is_encrypted and not doc.decrypt(""):
                raise ValueError("PDF requires password")
            return [page.extract_text() or "" for page in doc.pages]
    if engine == "pymupdf":
        import pymupdf
        with pymupdf.open(str(p)) as doc:
            if doc.needs_pass:
                raise ValueError("PDF requires password")
            return [page.get_text("text") or "" for page in doc]
    import pdfplumber
    with pdfplumber.open(p) as doc:
        return [page.extract_text() or "" for page in doc.pages]


def needs_ocr(text, allow_partial=False):
    return (not text.strip() or (not allow_partial and '�' in text)
            or '\x00' in text or '(cid:' in text or not re.search(r'[ぁ-ヿ一-鿿]', text))


def pdf(p, choice):
    engines = PDF_ENGINES if choice == "auto" else (choice,)
    problems = []
    candidate = None
    for eng in engines:
        try:
            pages = pdf_pages(p, eng)
        except Exception as e:
            problems.append(f"{eng}: {type(e).__name__}: {str(e)[:150]}")
            continue
        if not any(t.strip() for t in pages):
            problems.append(f"{eng}: no text layer, check scan/OCR")
            continue
        flags = [i for i,t in enumerate(pages,1) if needs_ocr(t)]
        if not flags:
            return pages, eng, flags, problems
        if candidate is None or len(flags) < len(candidate[2]):
            candidate = pages, eng, flags
        problems.append(f"{eng}: pages to inspect {flags[:16]}")
    if candidate:
        return (*candidate, problems)
    raise ValueError("No usable PDF text. Check installed local readers or OCR. "+" | ".join(problems))


class PdfReader:
    def __init__(self, engine=DEFAULT_PDF_ENGINE, model='off', store=None, repair=True, cache_dir=None):
        self.engine = engine
        self.model = model
        self.store = store
        self.repair = repair
        self.cache_dir = cache_dir
        self.session = None
        self.hints = {}

    def _session(self):
        if self.session is None:
            from pdf_repair import RepairSession
            self.session = RepairSession(self.cache_dir)
        return self.session

    def prime(self, paths):
        if self.repair and paths:
            with pdf_lock:
                self._session().prime(list(dict.fromkeys(paths)))

    def read(self, path):
        with pdf_lock, ExitStack() as locks:
            self.hints = {}
            try:
                pages, _, flags, _ = pdf(path, self.engine)
            except ValueError:
                pages, flags = [], []
            reader = None
            model_locked = False

            def ocr_factory():
                nonlocal reader, model_locked
                if self.model == 'off':
                    return None
                if reader is None:
                    if not model_locked:
                        locks.enter_context(self.store.operation)
                        model_locked = True
                    if not self.store.ready(self.model):
                        raise ValueError('请先在「台文转录」中下载所选 OCR 模型')
                    from script_ocr import Reader
                    reader = Reader(self.store.root, self.model)
                return reader

            if self.repair:
                import pymupdf
                try:
                    pages, self.hints = self._session().repair(path, pages, ocr_factory)
                except pymupdf.FileDataError:
                    # An alternate parser may still have extracted usable text.
                    pass
                else:
                    fallback = str.maketrans({k:v[0] for k,v in self.hints.items()})
                    flags = [i for i, text in enumerate(pages, 1)
                             if needs_ocr(text.translate(fallback), allow_partial=True)]
            if pages and not flags:
                return '\n'.join(pages)
            if self.model == 'off':
                raise ValueError('PDF 文字层不完整，请在设置的「台文转录」中启用 OCR 或更换解析库')
            return self.recognize(path, pages, flags, ocr_factory)

    def recognize(self, path, pages, flags, ocr_factory):
        import pymupdf

        with pymupdf.open(str(path)) as doc:
            if doc.needs_pass:
                raise ValueError('请先解除 PDF 的密码保护')
            if len(pages) != len(doc):
                pages = [''] * len(doc)
                flags = range(1, len(doc) + 1)
            reader = ocr_factory()
            for number in flags:
                page = doc[number - 1]
                result = reader.page(page)
                if not result.strip() and not page.get_pixmap(colorspace=pymupdf.csGRAY, dpi=36).is_unicolor:
                    raise ValueError(f'第 {number} 页未识别到文字，请检查台本或更换 OCR 模型')
                pages[number - 1] = result
        text = '\n'.join(pages)
        if not re.search(r'[ぁ-ヿ一-鿿]', text) and not any(k in text for k in self.hints):
            raise ValueError('OCR 未识别到日语正文，请检查台本')
        return text


HEADING = re.compile(r"(?:【|\[)?\s*(?:(?:トラック|track|chapter|場面)\s*[0-9０-９]+|第\s*[0-9０-９一二三四五六七八九十]+\s*[話章幕])\s*(?:】|\])?",re.I)
META = re.compile(r"(?:[◆■](?:場記|演出|ト書き)|※(?:SE|BGM|演出|指示|効果音|収録メモ))\s*[:：].*",re.I)
DIVIDER = re.compile(r"[─━=_＝◆■]{3,}")
BRACKET = re.compile(r"（[^（）\n]*）|\([^()\n]*\)|【[^【】\n]*】|\[[^\[\]\n]*\]|〈[^〈〉\n]*〉")
DIRECTION = re.compile(r"(?:小声|囁き声で|ささやき声で|耳元で|息を荒げて|部屋を見渡す|右耳|左耳|フェード(?:イン|アウト)|(?:SE|BGM|効果音|指示|演出|ト書き)\s*[:：].+)",re.I)
RUBY = re.compile(r"\{([^{}|\n]+)\|[ぁ-ヿー・]+\}|([一-鿿々]+)(?:\(([ぁ-ゖー]+)\)|（([ぁ-ゖー]+)）)")
REVIEW = re.compile(r"^([※＊#◆■《]|[0-9０-９]+$|https?://|目次|クレジット|.{1,18}[:：]|【|第.+[章話]|トラック|track|chapter)|[（(【〈《\[{]|心の声|モノローグ|分岐|未採用|選択肢|制作メモ|注意書き|購入|(?:\ufffd|\(cid:)",re.I)



def transform(line,speakers):
    s=line.strip()
    changes=[]
    def ruby(m):
        if not m[1] and re.fullmatch(r"[ぁあぃいぅうぇえぉおんはふっー]+",m[3] or m[4]):
            changes.append("possible vocal, kept")
            return m[2]+"　"+m[0][len(m[2]):]
        changes.append("reading")
        return m[1] or m[2]
    s=RUBY.sub(ruby,s)
    for _ in range(3):
        before=s
        s,n=speakers.subn("",s,count=1)
        if n:
            changes.append("speaker")
        def direction(m):
            inner=m[0][1:-1].strip()
            if DIRECTION.fullmatch(inner) and not re.search(r"[「『♡♥❤💢]",inner):
                changes.append("direction")
                return ""
            return m[0]
        s=BRACKET.sub(direction,s).strip()
        if before==s:
            break
    if re.fullmatch(r"【[ぁあぃいぅうぇえぉおんはふっァアィイゥウェエォオンッ♡♥❤💢…〜～ー、！!？?　 ]+】",s):
        changes.append("unwrapped vocal")
        s=s[1:-1].strip()
    if HEADING.fullmatch(s) or DIVIDER.fullmatch(s):
        return "",changes+["heading/separator"]
    if META.fullmatch(s) and not re.search(r"[「『♡♥❤💢]",s):
        return "",changes+["production note"]
    return s,changes
