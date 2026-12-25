"""Offline glyph evidence. Only native mappings may enter the shared cache."""
import hashlib
import sqlite3
import unicodedata
from pathlib import Path


def _valid(char):
    return (isinstance(char, str) and len(char) == 1
            and char not in '\ufffc\ufffd□'
            and unicodedata.category(char)[0] in 'LNPS')


def _key(signature):
    if isinstance(signature, str) and signature.strip():
        return hashlib.sha256(signature.encode('utf8', 'surrogatepass')).digest()


class GlyphCache:
    """Store unordered signature digests and Unicode scalars. Zero means conflict."""

    def __init__(self, cache_dir: Path | None):
        self._dir = cache_dir
        self._db = None
        self._pending = {}

    def _connect(self):
        if self._db is None:
            self._dir.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self._dir / 'pdf-glyphs-v1.sqlite3', timeout=1)
            try:
                db.execute('CREATE TABLE IF NOT EXISTS glyphs '
                           '(key BLOB PRIMARY KEY, scalar INTEGER NOT NULL) WITHOUT ROWID')
            except sqlite3.Error:
                db.close()
                raise
            self._db = db
        return self._db

    def learn(self, signature: str, character: str):
        """Caller must establish native provenance. Never pass OCR or inferred text."""
        key = _key(signature)
        if key is None or not _valid(character):
            return
        value = ord(character)
        self._pending[key] = value if self._pending.get(key, value) == value else 0

    def lookup(self, signature: str) -> str | None:
        key = _key(signature)
        if key is None:
            return None
        value = self._pending.get(key)
        if self._dir is not None:
            try:
                row = self._connect().execute(
                    'SELECT scalar FROM glyphs WHERE key = ?', (key,)).fetchone()
            except (OSError, sqlite3.Error):
                return None
            if row:
                if value is not None and value != row[0]:
                    return None
                value = row[0]
        if isinstance(value, int) and 0 < value <= 0x10ffff and _valid(chr(value)):
            return chr(value)
        return None

    def flush(self):
        if self._dir is None:
            return
        try:
            if self._pending:
                # Compare at write time so concurrent works cannot undo a conflict.
                with self._connect() as db:
                    db.executemany(
                        'INSERT INTO glyphs(key, scalar) VALUES (?, ?) '
                        'ON CONFLICT(key) DO UPDATE SET scalar = 0 '
                        'WHERE glyphs.scalar != excluded.scalar', self._pending.items())
                self._pending.clear()
        except (OSError, sqlite3.Error):
            # Leave pending entries available for retry. Never log document data.
            pass
        finally:
            if self._db is not None:
                self._db.close()
                self._db = None


def vote_ocr(reader, samples) -> str | None:
    """Require unanimous exact matches in two distinct contexts, including at most
    one isolated-glyph vote. Repeated contexts can still veto a result.
    """
    contexts = set()
    winner = None
    for image, prefix, suffix in samples:
        size = len(prefix) + 1 + len(suffix)
        try:
            # NDL count is a length class, not the number of code points.
            result = reader.recognize(image.convert('RGB'), 3 if size <= 30 else 2 if size <= 50 else 1)
        except Exception:
            continue
        if (not isinstance(result, str) or len(result) != size
                or not result.startswith(prefix) or not result.endswith(suffix)):
            continue
        char = result[len(prefix)]
        if not _valid(char):
            continue
        if winner is not None and winner != char:
            return None
        winner = char
        contexts.add((prefix, suffix))
    return winner if len(contexts) >= 2 else None
