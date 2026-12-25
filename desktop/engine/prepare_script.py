"""Local TXT and PDF extraction and dialogue cleanup."""
import re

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


def pdf(p, choice):
    engines = ("pypdf","pymupdf","pdfplumber") if choice == "auto" else (choice,)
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
        flags = [i for i,t in enumerate(pages,1) if not t.strip() or
                 "\ufffd" in t or "\x00" in t or "(cid:" in t or not re.search(r"[ぁ-ヿ一-鿿]",t)]
        if not flags:
            return pages, eng, flags, problems
        if candidate is None or len(flags) < len(candidate[2]):
            candidate = pages, eng, flags
        problems.append(f"{eng}: pages to inspect {flags[:16]}")
    if candidate:
        return (*candidate, problems)
    raise ValueError("No usable PDF text. Check installed local readers or OCR. "+" | ".join(problems))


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
