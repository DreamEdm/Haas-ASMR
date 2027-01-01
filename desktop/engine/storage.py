import hashlib
import json
import os
from pathlib import Path as SystemPath
import tempfile

def display_path(value):
    if value.startswith('\\\\?\\UNC\\'):
        return '\\\\'+value[8:]
    if value.startswith('\\\\?\\') and value[5:7]==':\\':
        return value[4:]
    return value

class Path(SystemPath):
    """Keep normal names in the UI and cache keys, extend only Windows I/O paths."""
    def __fspath__(self):
        value=str(self)
        if (os.name!='nt' or not os.path.isabs(value) or value.startswith(('\\\\?\\','\\\\.\\'))
                or len(value.encode('utf-16-le','surrogatepass'))<248*2):
            return value
        value=os.path.normpath(value)
        return '\\\\?\\UNC\\'+value[2:] if value.startswith('\\\\') else '\\\\?\\'+value

    def resolve(self,strict=False):
        return Path(display_path(str(super().resolve(strict=strict))))

ENGINE=Path(__file__).resolve().parent
ROOT=ENGINE.parent.parent
CATEGORIES={'ja':-1,'zh':-1,'summary':-1,'batches':7,'scripts':7,'bank':7,'audio':0}

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def write(path,data,overwrite=True):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not isinstance(data,bytes):
        data=data.encode('utf-8')
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.haas-',suffix='.tmp')
    temp=Path(name)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if temp.read_bytes()!=data:
            raise ValueError('写入校验失败')
        if overwrite:
            temp.replace(path)
        else:
            temp.rename(path)
    finally:
        temp.unlink(missing_ok=True)

def save(path,value):
    write(path,json.dumps(value,ensure_ascii=False,indent=1))

def read(path,default=None):
    return json.loads(path.read_text('utf-8-sig')) if path.is_file() else default

def rules():
    base=ENGINE/'rules'
    return {p.relative_to(base).as_posix():p.read_text('utf-8-sig') for p in sorted(base.rglob('*.md'))}

def fingerprint(path):
    p=Path(path)
    s=p.stat()
    return [str(p),s.st_size,s.st_mtime_ns]

def inside(path,root):
    return path.resolve().is_relative_to(root.resolve())
